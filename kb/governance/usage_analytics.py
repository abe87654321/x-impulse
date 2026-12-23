"""用量分析看板 —— FR-08-10。

按时间、部门、场景三个维度下钻统计：提问量、活跃用户、解决率（未拒答占比）、
点踩/点赞、专家咨询量（被分配给专家的反馈）与平均响应耗时。
部门来自答案引用命中的文档部门；无引用的查询归入 `unknown`。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env

USAGE_DIMENSIONS = frozenset({"day", "department", "scenario", "intent"})


class UsageAnalyticsError(ValueError):
    """用量分析参数非法。"""


@dataclass(frozen=True)
class UsageMetrics:
    questions: int = 0
    active_users: int = 0
    answered: int = 0
    refused: int = 0
    downvotes: int = 0
    upvotes: int = 0
    expert_consultations: int = 0
    avg_latency_ms: float | None = None

    @property
    def resolved_rate(self) -> float:
        if self.questions <= 0:
            return 0.0
        return round(self.answered / self.questions, 4)

    def to_dict(self) -> dict[str, object]:
        return {
            "questions": self.questions,
            "active_users": self.active_users,
            "answered": self.answered,
            "refused": self.refused,
            "resolved_rate": self.resolved_rate,
            "downvotes": self.downvotes,
            "upvotes": self.upvotes,
            "expert_consultations": self.expert_consultations,
            "avg_latency_ms": self.avg_latency_ms,
        }


@dataclass(frozen=True)
class UsageRow:
    key: str
    metrics: UsageMetrics

    def to_dict(self) -> dict[str, object]:
        return {"key": self.key, **self.metrics.to_dict()}


@dataclass(frozen=True)
class UsageAggregate:
    summary: UsageMetrics
    rows: tuple[UsageRow, ...]


@dataclass(frozen=True)
class UsageQuery:
    tenant_id: str
    start: datetime | None = None
    end: datetime | None = None
    group_by: str | None = None
    department: str | None = None
    scenario: str | None = None


class UsageAnalyticsRepository(Protocol):
    async def aggregate(self, query: UsageQuery) -> UsageAggregate: ...


@dataclass(frozen=True)
class UsageReport:
    summary: UsageMetrics
    rows: tuple[UsageRow, ...]
    group_by: str | None
    start: datetime | None
    end: datetime | None
    department: str | None
    scenario: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "summary": self.summary.to_dict(),
            "rows": [row.to_dict() for row in self.rows],
            "group_by": self.group_by,
            "filters": {
                "from": None if self.start is None else self.start.isoformat(),
                "to": None if self.end is None else self.end.isoformat(),
                "department": self.department,
                "scenario": self.scenario,
            },
        }


class UsageAnalyticsService:
    def __init__(self, repository: UsageAnalyticsRepository) -> None:
        self._repo = repository

    async def overview(
        self,
        tenant_id: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        group_by: str | None = None,
        department: str | None = None,
        scenario: str | None = None,
    ) -> UsageReport:
        if group_by is not None and group_by not in USAGE_DIMENSIONS:
            raise UsageAnalyticsError(f"未知分组维度：{group_by}")
        if start is not None and end is not None and start >= end:
            raise UsageAnalyticsError("from 必须早于 to")
        query = UsageQuery(
            tenant_id=tenant_id,
            start=start,
            end=end,
            group_by=group_by,
            department=department,
            scenario=scenario,
        )
        aggregate = await self._repo.aggregate(query)
        return UsageReport(
            summary=aggregate.summary,
            rows=aggregate.rows,
            group_by=group_by,
            start=start,
            end=end,
            department=department,
            scenario=scenario,
        )


_BASE_CTE = """
WITH latest_answers AS (
    SELECT DISTINCT ON (a.query_id)
           a.answer_id, a.query_id, a.refused, a.latency_ms
    FROM answers a
    ORDER BY a.query_id, a.created_at DESC, a.answer_id DESC
),
base AS (
    SELECT q.query_id,
           q.principal_id,
           q.channel,
           COALESCE(q.intent_class, 'unknown') AS intent_class,
           q.created_at,
           COALESCE(la.refused, false) AS refused,
           la.answer_id,
           la.latency_ms,
           COALESCE((
               SELECT d.department
               FROM citations c
               JOIN documents d ON d.tenant_id = c.tenant_id AND d.doc_id = c.doc_id
               WHERE c.tenant_id = q.tenant_id
                 AND c.answer_id = la.answer_id
                 AND d.department IS NOT NULL
               ORDER BY d.department
               LIMIT 1
           ), 'unknown') AS department,
           EXISTS (
               SELECT 1 FROM feedback f
               WHERE f.tenant_id = q.tenant_id
                 AND f.answer_id = la.answer_id
                 AND f.rating = -1
           ) AS downvoted,
           EXISTS (
               SELECT 1 FROM feedback f
               WHERE f.tenant_id = q.tenant_id
                 AND f.answer_id = la.answer_id
                 AND f.rating = 1
           ) AS upvoted,
           EXISTS (
               SELECT 1 FROM feedback f
               WHERE f.tenant_id = q.tenant_id
                 AND f.answer_id = la.answer_id
                 AND f.assigned_to IS NOT NULL
           ) AS expert_consulted
    FROM queries q
    LEFT JOIN latest_answers la ON la.query_id = q.query_id
    WHERE q.tenant_id = $1
      AND ($2::timestamptz IS NULL OR q.created_at >= $2)
      AND ($3::timestamptz IS NULL OR q.created_at < $3)
),
filtered AS (
    SELECT * FROM base
    WHERE ($4::text IS NULL OR department = $4)
      AND ($5::text IS NULL OR channel = $5)
)
"""

_METRIC_COLUMNS = """
       count(*) AS questions,
       count(DISTINCT principal_id) AS active_users,
       count(*) FILTER (WHERE answer_id IS NOT NULL AND NOT refused) AS answered,
       count(*) FILTER (WHERE refused) AS refused,
       count(*) FILTER (WHERE downvoted) AS downvotes,
       count(*) FILTER (WHERE upvoted) AS upvotes,
       count(*) FILTER (WHERE expert_consulted) AS expert_consultations,
       avg(latency_ms)::double precision AS avg_latency_ms
"""

_SUMMARY_SQL = _BASE_CTE + f"SELECT {_METRIC_COLUMNS} FROM filtered"  # noqa: S608

_GROUP_EXPRESSIONS = {
    "day": "to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD')",
    "department": "department",
    "scenario": "channel",
    "intent": "intent_class",
}


class PostgresUsageAnalyticsRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def aggregate(self, query: UsageQuery) -> UsageAggregate:
        group_expr = (
            "'all'" if query.group_by is None else _GROUP_EXPRESSIONS[query.group_by]
        )
        rows_sql = _BASE_CTE + (  # noqa: S608 - group_expr 来自静态映射，无外部输入
            f"SELECT {group_expr} AS key, {_METRIC_COLUMNS} "  # noqa: S608
            "FROM filtered GROUP BY 1 ORDER BY 1"
        )
        params = (
            query.tenant_id,
            query.start,
            query.end,
            query.department,
            query.scenario,
        )
        conn = await asyncpg.connect(self._dsn)
        try:
            summary_row = await conn.fetchrow(_SUMMARY_SQL, *params)
            row_records = await conn.fetch(rows_sql, *params)
        finally:
            await conn.close()
        summary = _metrics_from_row(summary_row) if summary_row is not None else UsageMetrics()
        rows = tuple(
            UsageRow(key=str(record["key"]), metrics=_metrics_from_row(record))
            for record in row_records
        )
        return UsageAggregate(summary=summary, rows=rows)


def _metrics_from_row(row: Mapping[str, object]) -> UsageMetrics:
    latency = row["avg_latency_ms"]
    return UsageMetrics(
        questions=int(str(row["questions"] or 0)),
        active_users=int(str(row["active_users"] or 0)),
        answered=int(str(row["answered"] or 0)),
        refused=int(str(row["refused"] or 0)),
        downvotes=int(str(row["downvotes"] or 0)),
        upvotes=int(str(row["upvotes"] or 0)),
        expert_consultations=int(str(row["expert_consultations"] or 0)),
        avg_latency_ms=None if latency is None else float(str(latency)),
    )


__all__ = [
    "PostgresUsageAnalyticsRepository",
    "USAGE_DIMENSIONS",
    "UsageAggregate",
    "UsageAnalyticsError",
    "UsageAnalyticsRepository",
    "UsageAnalyticsService",
    "UsageMetrics",
    "UsageQuery",
    "UsageReport",
    "UsageRow",
]
