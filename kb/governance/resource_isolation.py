"""索引侧资源隔离 —— FR-16-05。

配置索引任务批处理窗口与查询预留容量：启用后索引流水线仅允许在窗口内执行，
窗口外抛出 `IndexingDeferredError` 交给调度器延后（不 sleep 重试，遵守 I-9）。
配置存 `service_settings`（`resources.index_gpu_window`）。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Protocol

from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

INDEX_GPU_WINDOW_KEY = "resources.index_gpu_window"
_FIELDS = frozenset(
    {
        "enabled",
        "window_start",
        "window_end",
        "max_index_concurrency",
        "query_reserved_capacity_pct",
    }
)


class ResourceIsolationError(ValueError):
    """资源隔离策略非法。"""


class IndexingDeferredError(RuntimeError):
    """索引任务不在允许的批处理窗口内，应由调度器延后。"""

    def __init__(self, message: str, *, retry_at: datetime | None = None) -> None:
        super().__init__(message)
        self.retry_at = retry_at


@dataclass(frozen=True)
class ResourcePolicy:
    enabled: bool = False
    window_start: str = "00:00"
    window_end: str = "23:59"
    max_index_concurrency: int = 1
    query_reserved_capacity_pct: int = 20

    def to_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "max_index_concurrency": self.max_index_concurrency,
            "query_reserved_capacity_pct": self.query_reserved_capacity_pct,
        }


@dataclass(frozen=True)
class IndexAdmissionDecision:
    allowed: bool
    reason: str
    next_window_start: datetime | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "next_window_start": (
                None if self.next_window_start is None else self.next_window_start.isoformat()
            ),
        }


class IndexingLease:
    def __init__(
        self,
        decision: IndexAdmissionDecision,
        release: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.decision = decision
        self._release = release

    async def release(self) -> None:
        if self._release is not None:
            await self._release()


class IndexingGate(Protocol):
    async def acquire(
        self, tenant_id: str, source_id: str, *, now: datetime | None = None
    ) -> IndexingLease: ...


class ResourceIsolationService:
    def __init__(
        self,
        settings: SettingsStore,
        *,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._writers = writers
        self._readers = readers
        self._clock = clock or (lambda: datetime.now(UTC))

    async def policy_for(self, tenant_id: str) -> ResourcePolicy:
        stored = await self._settings.load(tenant_id)
        raw = stored.get(INDEX_GPU_WINDOW_KEY)
        if raw is None:
            return ResourcePolicy()
        return _parse_policy(raw)  # type: ignore[arg-type]

    async def update_policy(
        self,
        roles: Sequence[str],
        tenant_id: str,
        updates: Mapping[str, object],
        *,
        updated_by: str,
    ) -> ResourcePolicy:
        if not any(role in self._writers for role in roles):
            raise SettingsWriteDenied("当前角色无权修改资源隔离策略")
        if not isinstance(updates, Mapping) or not updates:
            raise ResourceIsolationError("没有需要修改的字段")
        unknown = set(updates) - _FIELDS
        if unknown:
            raise ResourceIsolationError(f"未知字段：{sorted(unknown)}")
        merged = (await self.policy_for(tenant_id)).to_dict()
        merged.update(dict(updates))
        policy = _parse_policy(merged)
        await self._settings.put(
            tenant_id, INDEX_GPU_WINDOW_KEY, policy.to_dict(), updated_by
        )
        return policy

    async def acquire(
        self, tenant_id: str, source_id: str, *, now: datetime | None = None
    ) -> IndexingLease:
        return IndexingLease(await self.admit(tenant_id, source_id, now=now))

    async def admit(
        self, tenant_id: str, source_id: str, *, now: datetime | None = None
    ) -> IndexAdmissionDecision:
        del source_id
        policy = await self.policy_for(tenant_id)
        if not policy.enabled:
            return IndexAdmissionDecision(True, "isolation_disabled")
        moment = now or self._clock()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        current = moment.astimezone(UTC)
        start = _hhmm(policy.window_start)
        end = _hhmm(policy.window_end)
        cur = current.time()
        if start <= end:
            allowed = start <= cur < end
        else:
            allowed = cur >= start or cur < end
        if allowed:
            return IndexAdmissionDecision(True, "within_index_window")
        next_start = _next_window_start(current, start, end, cur)
        return IndexAdmissionDecision(False, "outside_index_window", next_start)


def _hhmm(value: str) -> time:
    parts = value.split(":")
    if len(parts) != 2:
        raise ResourceIsolationError("时间格式必须是 HH:MM")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ResourceIsolationError("时间格式必须是 HH:MM") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ResourceIsolationError("时间超出范围")
    return time(hour=hour, minute=minute)


def _parse_policy(raw: Mapping[str, object]) -> ResourcePolicy:
    if not isinstance(raw, Mapping):
        raise ResourceIsolationError("策略必须是对象")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise ResourceIsolationError(f"未知字段：{sorted(unknown)}")
    default = ResourcePolicy()
    enabled = raw.get("enabled", default.enabled)
    if not isinstance(enabled, bool):
        raise ResourceIsolationError("enabled 必须是布尔值")
    window_start = raw.get("window_start", default.window_start)
    window_end = raw.get("window_end", default.window_end)
    if not isinstance(window_start, str) or not isinstance(window_end, str):
        raise ResourceIsolationError("window_start/window_end 必须是 HH:MM")
    _hhmm(window_start)
    _hhmm(window_end)
    concurrency = raw.get("max_index_concurrency", default.max_index_concurrency)
    if isinstance(concurrency, bool) or not isinstance(concurrency, int) or concurrency <= 0:
        raise ResourceIsolationError("max_index_concurrency 必须是正整数")
    reserved = raw.get(
        "query_reserved_capacity_pct", default.query_reserved_capacity_pct
    )
    if (
        isinstance(reserved, bool)
        or not isinstance(reserved, int)
        or not 0 <= reserved <= 99
    ):
        raise ResourceIsolationError("query_reserved_capacity_pct 必须在 0..99 之间")
    return ResourcePolicy(
        enabled=enabled,
        window_start=window_start,
        window_end=window_end,
        max_index_concurrency=concurrency,
        query_reserved_capacity_pct=reserved,
    )


def _next_window_start(
    current: datetime, start: time, end: time, cur: time
) -> datetime:
    candidate = datetime.combine(current.date(), start, tzinfo=UTC)
    if start <= end:
        if cur >= end:
            candidate += timedelta(days=1)
        return candidate
    # 跨午夜窗口
    if end <= cur < start:
        return candidate
    if cur >= start:
        return candidate + timedelta(days=1)
    return candidate


__all__ = [
    "INDEX_GPU_WINDOW_KEY",
    "IndexAdmissionDecision",
    "IndexingDeferredError",
    "IndexingGate",
    "IndexingLease",
    "ResourceIsolationError",
    "ResourceIsolationService",
    "ResourcePolicy",
]
