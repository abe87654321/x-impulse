"""SLO 定义与错误预算燃尽 —— FR-15-07。

对可用性、端到端延迟 P95、引用覆盖率定义目标与错误预算，计算燃尽率，
超出预算即列入 alerts；目标存 `service_settings`（`observability.slo_targets`）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from kb.governance.observability import OperationalMetrics
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

SLO_TARGETS_KEY = "observability.slo_targets"
_TARGET_FIELDS = frozenset(
    {
        "availability_target",
        "latency_p95_target_ms",
        "citation_coverage_target",
        "window_days",
    }
)


class SloError(ValueError):
    """SLO 配置非法。"""


class SloMetricsRepository(Protocol):
    async def collect(
        self, tenant_id: str, *, window_minutes: int
    ) -> OperationalMetrics: ...


@dataclass(frozen=True)
class SloTargets:
    availability_target: float = 0.99
    latency_p95_target_ms: int = 2000
    citation_coverage_target: float = 0.9
    window_days: int = 30

    def to_dict(self) -> dict[str, object]:
        return {
            "availability_target": self.availability_target,
            "latency_p95_target_ms": self.latency_p95_target_ms,
            "citation_coverage_target": self.citation_coverage_target,
            "window_days": self.window_days,
        }


class SloService:
    def __init__(
        self,
        repository: SloMetricsRepository,
        *,
        settings: SettingsStore | None = None,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._settings = settings
        self._writers = writers
        self._readers = readers
        self._clock = clock or (lambda: datetime.now(UTC))

    async def targets_for(self, tenant_id: str) -> SloTargets:
        if self._settings is None:
            return SloTargets()
        stored = await self._settings.load(tenant_id)
        raw = stored.get(SLO_TARGETS_KEY)
        if raw is None:
            return SloTargets()
        return _parse_targets(raw)  # type: ignore[arg-type]

    async def update_targets(
        self,
        roles: Sequence[str],
        tenant_id: str,
        updates: Mapping[str, object],
        *,
        updated_by: str,
    ) -> SloTargets:
        if not any(role in self._writers for role in roles):
            raise SettingsWriteDenied("当前角色无权修改 SLO 目标")
        if not isinstance(updates, Mapping) or not updates:
            raise SloError("没有需要修改的 SLO 目标")
        unknown = set(updates) - _TARGET_FIELDS
        if unknown:
            raise SloError(f"未知字段：{sorted(unknown)}")
        merged = (await self.targets_for(tenant_id)).to_dict()
        merged.update(dict(updates))
        targets = _parse_targets(merged)
        if self._settings is None:
            raise SloError("未配置设置存储")
        await self._settings.put(
            tenant_id, SLO_TARGETS_KEY, targets.to_dict(), updated_by
        )
        return targets

    async def report(
        self, roles: Sequence[str], tenant_id: str
    ) -> dict[str, object]:
        if not any(role in self._readers for role in roles):
            raise SettingsWriteDenied("当前角色无权读取 SLO 报告")
        targets = await self.targets_for(tenant_id)
        metrics = await self._repo.collect(
            tenant_id, window_minutes=targets.window_days * 24 * 60
        )
        availability_actual = (
            min(1.0, metrics.answers / metrics.questions)
            if metrics.questions > 0
            else 1.0
        )
        citation_actual = (
            metrics.answers_with_citations / metrics.answers
            if metrics.answers > 0
            else 1.0
        )
        latency_actual = float(metrics.p95_latency_ms or 0.0)
        slos = {
            "availability": _ratio_slo(
                "availability", availability_actual, targets.availability_target
            ),
            "latency": _latency_slo(
                latency_actual, targets.latency_p95_target_ms
            ),
            "citation_coverage": _ratio_slo(
                "citation_coverage", citation_actual, targets.citation_coverage_target
            ),
        }
        alerts = [name for name, item in slos.items() if not item["compliant"]]
        now = self._clock()
        return {
            "generated_at": now.isoformat(),
            "targets": targets.to_dict(),
            "metrics": {
                "questions": metrics.questions,
                "answers": metrics.answers,
                "answers_with_citations": metrics.answers_with_citations,
                "p95_latency_ms": metrics.p95_latency_ms,
            },
            "slos": slos,
            "alerts": alerts,
        }


def _ratio_slo(name: str, actual: float, target: float) -> dict[str, object]:
    allowed_shortfall = max(0.0, 1.0 - target)
    shortfall = max(0.0, 1.0 - actual)
    if allowed_shortfall <= 0:
        burn_rate = 0.0 if shortfall <= 0 else 999.0
    else:
        burn_rate = shortfall / allowed_shortfall
    return {
        "name": name,
        "target": target,
        "actual": round(actual, 6),
        "compliant": actual >= target,
        "burn_rate": round(burn_rate, 6),
        "error_budget_remaining_pct": round(max(0.0, 1.0 - burn_rate) * 100, 2),
    }


def _latency_slo(actual_ms: float, target_ms: int) -> dict[str, object]:
    burn_rate = actual_ms / target_ms if target_ms > 0 else 999.0
    return {
        "name": "latency",
        "target_ms": target_ms,
        "actual_ms": actual_ms,
        "compliant": actual_ms <= target_ms,
        "burn_rate": round(burn_rate, 6),
        "error_budget_remaining_pct": round(max(0.0, 1.0 - burn_rate) * 100, 2),
    }


def _parse_targets(raw: Mapping[str, object]) -> SloTargets:
    unknown = set(raw) - _TARGET_FIELDS
    if unknown:
        raise SloError(f"未知字段：{sorted(unknown)}")
    availability = raw.get("availability_target", 0.99)
    coverage = raw.get("citation_coverage_target", 0.9)
    latency = raw.get("latency_p95_target_ms", 2000)
    window_days = raw.get("window_days", 30)
    if not isinstance(availability, (int, float)) or isinstance(availability, bool):
        raise SloError("availability_target 必须是数字")
    if not 0 < float(availability) <= 1:
        raise SloError("availability_target 必须在 (0, 1] 之间")
    if not isinstance(coverage, (int, float)) or isinstance(coverage, bool):
        raise SloError("citation_coverage_target 必须是数字")
    if not 0 < float(coverage) <= 1:
        raise SloError("citation_coverage_target 必须在 (0, 1] 之间")
    if isinstance(latency, bool) or not isinstance(latency, int) or latency <= 0:
        raise SloError("latency_p95_target_ms 必须是正整数")
    if (
        isinstance(window_days, bool)
        or not isinstance(window_days, int)
        or not 1 <= window_days <= 365
    ):
        raise SloError("window_days 必须在 1..365 之间")
    return SloTargets(
        availability_target=float(availability),
        latency_p95_target_ms=latency,
        citation_coverage_target=float(coverage),
        window_days=window_days,
    )


__all__ = [
    "SLO_TARGETS_KEY",
    "SloError",
    "SloMetricsRepository",
    "SloService",
    "SloTargets",
]
