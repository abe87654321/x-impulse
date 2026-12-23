"""运营视角看板 —— FR-15-06。

面向管理员的运营指标：答案空答率、低置信占比、点踩率、检索失败 Top-N、
知识盲区（复用 FR-08-08 盲区报告）。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env


class OperationsDashboardError(ValueError):
    """运营看板参数非法。"""


class OperationsDashboardRepository(Protocol):
    async def load(
        self,
        tenant_id: str,
        *,
        since: datetime,
        top_n: int,
        low_confidence_threshold: float,
    ) -> dict[str, object]: ...


_METRICS_SQL = """
SELECT
  (SELECT count(*) FROM answers a
    WHERE a.tenant_id = $1 AND a.created_at >= $2) AS answers,
  (SELECT count(*) FROM answers a
    WHERE a.tenant_id = $1 AND a.created_at >= $2
      AND (a.refused OR btrim(a.text) = '')) AS empty_answers,
  (SELECT count(*) FROM answers a
    WHERE a.tenant_id = $1 AND a.created_at >= $2
      AND a.confidence IS NOT NULL) AS confidence_samples,
  (SELECT count(*) FROM answers a
    WHERE a.tenant_id = $1 AND a.created_at >= $2
      AND a.confidence IS NOT NULL AND a.confidence < $3) AS low_confidence_answers,
  (SELECT count(*) FROM answers a
    WHERE a.tenant_id = $1 AND a.created_at >= $2
      AND EXISTS (
        SELECT 1 FROM feedback f
        WHERE f.tenant_id = a.tenant_id AND f.answer_id = a.answer_id
          AND f.rating = -1
      )) AS downvoted_answers
"""

_FAILURES_SQL = """
WITH latest AS (
    SELECT DISTINCT ON (a.query_id)
           a.answer_id, a.query_id, a.refused, a.refusal_reason
    FROM answers a
    ORDER BY a.query_id, a.created_at DESC, a.answer_id DESC
)
SELECT q.text_hash,
       (array_agg(q.raw_text ORDER BY q.created_at DESC)
            FILTER (WHERE q.raw_text IS NOT NULL))[1] AS sample_question,
       count(*) AS question_count,
       mode() WITHIN GROUP (
           ORDER BY COALESCE(l.refusal_reason, 'no_answer')
       ) AS top_refusal_reason,
       max(q.created_at) AS last_asked_at
FROM queries q
LEFT JOIN latest l ON l.query_id = q.query_id
WHERE q.tenant_id = $1
  AND q.created_at >= $2
  AND (l.answer_id IS NULL OR l.refused
       OR l.refusal_reason IN ('no_evidence', 'no_grounded_sentence'))
GROUP BY q.text_hash
ORDER BY question_count DESC, last_asked_at DESC
LIMIT $3
"""


class PostgresOperationsDashboardRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load(
        self,
        tenant_id: str,
        *,
        since: datetime,
        top_n: int,
        low_confidence_threshold: float,
    ) -> dict[str, object]:
        conn = await asyncpg.connect(self._dsn)
        try:
            metrics = await conn.fetchrow(
                _METRICS_SQL, tenant_id, since, low_confidence_threshold
            )
            failures = await conn.fetch(_FAILURES_SQL, tenant_id, since, top_n)
        finally:
            await conn.close()
        assert metrics is not None
        return {
            "answers": int(metrics["answers"] or 0),
            "empty_answers": int(metrics["empty_answers"] or 0),
            "confidence_samples": int(metrics["confidence_samples"] or 0),
            "low_confidence_answers": int(metrics["low_confidence_answers"] or 0),
            "downvoted_answers": int(metrics["downvoted_answers"] or 0),
            "retrieval_failures": [
                {
                    "text_hash": str(row["text_hash"]),
                    "sample_question": (
                        None if row["sample_question"] is None else str(row["sample_question"])
                    ),
                    "question_count": int(row["question_count"] or 0),
                    "top_refusal_reason": (
                        None
                        if row["top_refusal_reason"] is None
                        else str(row["top_refusal_reason"])
                    ),
                    "last_asked_at": (
                        None if row["last_asked_at"] is None else row["last_asked_at"].isoformat()
                    ),
                }
                for row in failures
            ],
        }


class OperationsDashboardService:
    def __init__(
        self,
        repository: OperationsDashboardRepository,
        *,
        gaps: object | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._gaps = gaps
        self._clock = clock or (lambda: datetime.now(UTC))

    async def report(
        self,
        tenant_id: str,
        *,
        window_minutes: int = 1440,
        low_confidence_threshold: float = 0.5,
        top_n: int = 10,
    ) -> dict[str, object]:
        if (
            isinstance(window_minutes, bool)
            or window_minutes <= 0
            or window_minutes > 10080
        ):
            raise OperationsDashboardError("window_minutes 必须在 1..10080 之间")
        if not 0.0 <= low_confidence_threshold <= 1.0:
            raise OperationsDashboardError("low_confidence_threshold 必须在 0..1 之间")
        if isinstance(top_n, bool) or top_n <= 0 or top_n > 100:
            raise OperationsDashboardError("top_n 必须在 1..100 之间")
        now = self._clock()
        since = now - timedelta(minutes=window_minutes)
        raw = await self._repo.load(
            tenant_id,
            since=since,
            top_n=top_n,
            low_confidence_threshold=low_confidence_threshold,
        )
        answers = int(str(raw.get("answers", 0) or 0))
        samples = int(str(raw.get("confidence_samples", 0) or 0))
        metrics = {
            "answers": answers,
            "empty_answer_rate": _rate(int(str(raw.get("empty_answers", 0) or 0)), answers),
            "low_confidence_ratio": _rate(
                int(str(raw.get("low_confidence_answers", 0) or 0)), samples
            ),
            "downvote_rate": _rate(
                int(str(raw.get("downvoted_answers", 0) or 0)), answers
            ),
        }
        blind_spots: list[object] = []
        if self._gaps is not None:
            gap_report = await self._gaps.report(  # type: ignore[attr-defined]
                tenant_id, start=since, min_count=1, limit=top_n
            )
            gaps_value = gap_report.to_dict().get("gaps", [])
            blind_spots = list(gaps_value) if isinstance(gaps_value, list) else []
        failures_value = raw.get("retrieval_failures", [])
        failures = list(failures_value) if isinstance(failures_value, list) else []
        return {
            "metrics": metrics,
            "retrieval_failures": failures,
            "blind_spots": blind_spots,
            "filters": {
                "from": since.isoformat(),
                "to": now.isoformat(),
                "window_minutes": window_minutes,
                "low_confidence_threshold": low_confidence_threshold,
                "top_n": top_n,
            },
        }


def _rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 6)


__all__ = [
    "OperationsDashboardError",
    "OperationsDashboardRepository",
    "OperationsDashboardService",
    "PostgresOperationsDashboardRepository",
]
