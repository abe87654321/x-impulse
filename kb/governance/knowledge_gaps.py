"""知识盲区报告 —— FR-08-08。

汇总高频无答案问题（最新答案为拒答或没有答案的提问），按问题哈希聚合，
指出知识库缺口。默认不落提问原文（FR-12-16），因此 `sample_question`
只有显式开启留存后才有值，否则为 null，仅通过 text_hash 匿名标识。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env


class KnowledgeGapError(ValueError):
    """知识盲区报告参数非法。"""


@dataclass(frozen=True)
class KnowledgeGap:
    text_hash: str
    sample_question: str | None
    question_count: int
    distinct_users: int
    top_refusal_reason: str | None
    refusal_reasons: tuple[str, ...]
    channels: tuple[str, ...]
    last_asked_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "text_hash": self.text_hash,
            "sample_question": self.sample_question,
            "question_count": self.question_count,
            "distinct_users": self.distinct_users,
            "top_refusal_reason": self.top_refusal_reason,
            "refusal_reasons": list(self.refusal_reasons),
            "channels": list(self.channels),
            "last_asked_at": self.last_asked_at.isoformat(),
        }


class KnowledgeGapRepository(Protocol):
    async def report(
        self,
        tenant_id: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        min_count: int = 2,
        limit: int = 20,
    ) -> tuple[KnowledgeGap, ...]: ...


@dataclass(frozen=True)
class KnowledgeGapReport:
    gaps: tuple[KnowledgeGap, ...]
    start: datetime | None
    end: datetime | None
    min_count: int
    limit: int

    def to_dict(self) -> dict[str, object]:
        return {
            "gaps": [gap.to_dict() for gap in self.gaps],
            "filters": {
                "from": None if self.start is None else self.start.isoformat(),
                "to": None if self.end is None else self.end.isoformat(),
                "min_count": self.min_count,
                "limit": self.limit,
            },
        }


class KnowledgeGapService:
    def __init__(
        self,
        repository: KnowledgeGapRepository,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._clock = clock or (lambda: datetime.now(UTC))

    async def report(
        self,
        tenant_id: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        min_count: int = 2,
        limit: int = 20,
    ) -> KnowledgeGapReport:
        if min_count <= 0:
            raise KnowledgeGapError("min_count 必须是正整数")
        if limit <= 0 or limit > 1000:
            raise KnowledgeGapError("limit 必须在 1..1000 之间")
        if start is not None and end is not None and start >= end:
            raise KnowledgeGapError("from 必须早于 to")
        gaps = await self._repo.report(
            tenant_id, start=start, end=end, min_count=min_count, limit=limit
        )
        return KnowledgeGapReport(
            gaps=gaps,
            start=start,
            end=end,
            min_count=min_count,
            limit=limit,
        )


_GAP_SQL = """
WITH latest AS (
    SELECT DISTINCT ON (a.query_id)
           a.query_id, a.answer_id, a.refused, a.refusal_reason
    FROM answers a
    ORDER BY a.query_id, a.created_at DESC, a.answer_id DESC
)
SELECT q.text_hash,
       (array_agg(q.raw_text ORDER BY q.created_at DESC)
            FILTER (WHERE q.raw_text IS NOT NULL))[1] AS sample_question,
       count(*) AS question_count,
       count(DISTINCT q.principal_id) AS distinct_users,
       mode() WITHIN GROUP (
           ORDER BY COALESCE(la.refusal_reason, 'no_answer')
       ) AS top_refusal_reason,
       array_agg(DISTINCT COALESCE(la.refusal_reason, 'no_answer')) AS refusal_reasons,
       array_agg(DISTINCT q.channel) AS channels,
       max(q.created_at) AS last_asked_at
FROM queries q
LEFT JOIN latest la ON la.query_id = q.query_id
WHERE q.tenant_id = $1
  AND ($2::timestamptz IS NULL OR q.created_at >= $2)
  AND ($3::timestamptz IS NULL OR q.created_at < $3)
  AND (la.answer_id IS NULL OR la.refused)
GROUP BY q.text_hash
HAVING count(*) >= $4
ORDER BY question_count DESC, last_asked_at DESC
LIMIT $5
"""


class PostgresKnowledgeGapRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def report(
        self,
        tenant_id: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        min_count: int = 2,
        limit: int = 20,
    ) -> tuple[KnowledgeGap, ...]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_GAP_SQL, tenant_id, start, end, min_count, limit)
        finally:
            await conn.close()
        return tuple(_to_gap(row) for row in rows)


def _to_gap(row: asyncpg.Record) -> KnowledgeGap:
    reasons = row["refusal_reasons"] or []
    channels = row["channels"] or []
    top = row["top_refusal_reason"]
    return KnowledgeGap(
        text_hash=str(row["text_hash"]),
        sample_question=None if row["sample_question"] is None else str(row["sample_question"]),
        question_count=int(row["question_count"]),
        distinct_users=int(row["distinct_users"]),
        top_refusal_reason=None if top is None else str(top),
        refusal_reasons=tuple(sorted(str(item) for item in reasons)),
        channels=tuple(sorted(str(item) for item in channels)),
        last_asked_at=row["last_asked_at"],
    )


__all__ = [
    "KnowledgeGap",
    "KnowledgeGapError",
    "KnowledgeGapReport",
    "KnowledgeGapRepository",
    "KnowledgeGapService",
    "PostgresKnowledgeGapRepository",
]
