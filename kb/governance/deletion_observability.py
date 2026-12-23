"""删除链路可观测 —— FR-15-04。

按位置汇总 erasure_scopes 的成功/失败/待处理/跳过数量、平均逻辑→物理完成耗时与
最近错误；汇总限制处理对象数、抑制清单条目/命中数、未关闭删除请求数。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env


class DeletionObservabilityError(ValueError):
    """删除链路可观测参数非法。"""


@dataclass(frozen=True)
class LocationMetric:
    location_type: str
    total: int
    success: int
    failed: int
    pending: int
    skipped: int
    avg_transition_ms: float | None
    last_error: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "location_type": self.location_type,
            "total": self.total,
            "success": self.success,
            "failed": self.failed,
            "pending": self.pending,
            "skipped": self.skipped,
            "avg_transition_ms": self.avg_transition_ms,
            "last_error": self.last_error,
        }


@dataclass(frozen=True)
class DeletionObservabilityReport:
    locations: tuple[LocationMetric, ...]
    recent_requests: tuple[dict[str, object], ...]
    restriction_holds_active: int
    suppression_entries: int
    suppression_hits: int
    open_requests: int

    def to_dict(self) -> dict[str, object]:
        return {
            "locations": [item.to_dict() for item in self.locations],
            "recent_requests": [dict(item) for item in self.recent_requests],
            "restriction_holds_active": self.restriction_holds_active,
            "suppression_entries": self.suppression_entries,
            "suppression_hits": self.suppression_hits,
            "open_requests": self.open_requests,
        }


class DeletionObservabilityRepository(Protocol):
    async def load(
        self, tenant_id: str, *, since: datetime
    ) -> DeletionObservabilityReport: ...


_LOCATIONS_SQL = """
SELECT location_type,
       count(*) AS total,
       count(*) FILTER (WHERE status IN ('PHYSICAL_DONE', 'LOGICAL_DONE')) AS success,
       count(*) FILTER (WHERE status = 'FAILED') AS failed,
       count(*) FILTER (WHERE status = 'PENDING') AS pending,
       count(*) FILTER (WHERE status = 'SKIPPED') AS skipped,
       avg(EXTRACT(EPOCH FROM (physical_completed_at - logical_completed_at)) * 1000)
           FILTER (WHERE physical_completed_at IS NOT NULL AND logical_completed_at IS NOT NULL)
           ::double precision AS avg_transition_ms,
       max(last_error) FILTER (WHERE last_error IS NOT NULL) AS last_error
FROM erasure_scopes
WHERE tenant_id = $1
GROUP BY location_type
ORDER BY location_type
"""

_REQUESTS_SQL = """
SELECT request_id, trigger_type, state, received_at, deadline_at, completed_at
FROM erasure_requests
WHERE tenant_id = $1
ORDER BY received_at DESC
LIMIT 20
"""

_COUNTS_SQL = """
SELECT
  (SELECT count(*) FROM restriction_holds WHERE tenant_id = $1)
      AS restriction_holds_active,
  (SELECT count(*) FROM suppression_list WHERE tenant_id = $1) AS suppression_entries,
  (SELECT count(*) FROM audit_log
    WHERE tenant_id = $1 AND action = 'suppression_hit' AND ts >= $2) AS suppression_hits,
  (SELECT count(*) FROM erasure_requests
    WHERE tenant_id = $1 AND state NOT IN ('CLOSED', 'CERTIFIED', 'REJECTED', 'RESTRICTED'))
      AS open_requests
"""


class PostgresDeletionObservabilityRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load(
        self, tenant_id: str, *, since: datetime
    ) -> DeletionObservabilityReport:
        conn = await asyncpg.connect(self._dsn)
        try:
            location_rows = await conn.fetch(_LOCATIONS_SQL, tenant_id)
            request_rows = await conn.fetch(_REQUESTS_SQL, tenant_id)
            counts = await conn.fetchrow(_COUNTS_SQL, tenant_id, since)
        finally:
            await conn.close()
        locations = tuple(
            LocationMetric(
                location_type=str(row["location_type"]),
                total=int(row["total"] or 0),
                success=int(row["success"] or 0),
                failed=int(row["failed"] or 0),
                pending=int(row["pending"] or 0),
                skipped=int(row["skipped"] or 0),
                avg_transition_ms=(
                    None
                    if row["avg_transition_ms"] is None
                    else float(row["avg_transition_ms"])
                ),
                last_error=None if row["last_error"] is None else str(row["last_error"]),
            )
            for row in location_rows
        )
        recent_list: list[dict[str, object]] = []
        for row in request_rows:
            item: dict[str, object] = {
                "request_id": str(row["request_id"]),
                "trigger_type": str(row["trigger_type"]),
                "state": str(row["state"]),
                "received_at": _iso(row["received_at"]),
                "deadline_at": _iso(row["deadline_at"]),
                "completed_at": _iso(row["completed_at"]),
            }
            recent_list.append(item)
        recent = tuple(recent_list)
        return DeletionObservabilityReport(
            locations=locations,
            recent_requests=recent,
            restriction_holds_active=int(counts["restriction_holds_active"] or 0),
            suppression_entries=int(counts["suppression_entries"] or 0),
            suppression_hits=int(counts["suppression_hits"] or 0),
            open_requests=int(counts["open_requests"] or 0),
        )


def _iso(value: object) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


class DeletionObservabilityService:
    def __init__(
        self,
        repository: DeletionObservabilityRepository,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._clock = clock or (lambda: datetime.now(UTC))

    async def report(
        self, tenant_id: str, *, window_minutes: int = 1440
    ) -> dict[str, object]:
        if (
            isinstance(window_minutes, bool)
            or window_minutes <= 0
            or window_minutes > 10080
        ):
            raise DeletionObservabilityError("window_minutes 必须在 1..10080 之间")
        report = await self._repo.load(
            tenant_id, since=self._clock() - timedelta(minutes=window_minutes)
        )
        return report.to_dict()


__all__ = [
    "DeletionObservabilityError",
    "DeletionObservabilityReport",
    "DeletionObservabilityRepository",
    "DeletionObservabilityService",
    "LocationMetric",
    "PostgresDeletionObservabilityRepository",
]
