"""检索诊断追踪 —— FR-04-12。

为一次查询记录查询理解 / 改写结果与检索链路的每一段：
两路召回明细与得分、融合得分、二次校验拒绝数、重排前后排序、最终结果。
**不记录 chunk 正文**；诊断输出只含召回阶段已按权限过滤的候选 chunk_id / doc_id，
二次校验被拒的候选只计数、不暴露 ID（避免泄露无权内容的存在）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from kb.identity.permissions import DelegationContext
from kb.retrieval.models import RetrievedChunk
from kb.retrieval.query_rewrite import rewrite_query
from kb.retrieval.query_understanding import ResolvedTime, understand_query


@dataclass(frozen=True)
class ScoredHit:
    chunk_id: str
    doc_id: str
    score: float

    def to_dict(self) -> dict[str, object]:
        return {"chunk_id": self.chunk_id, "doc_id": self.doc_id, "score": self.score}


@dataclass(frozen=True)
class RetrievalTrace:
    query: str
    cache_hit: bool
    fusion: str
    bm25_weight: float
    vector_weight: float
    bm25: tuple[ScoredHit, ...]
    vector: tuple[ScoredHit, ...]
    fused: tuple[ScoredHit, ...]
    revalidation_rejected: int
    rerank_enabled: bool
    rerank_before: tuple[str, ...]
    rerank_after: tuple[str, ...]
    results: tuple[ScoredHit, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "cache_hit": self.cache_hit,
            "fusion": {
                "strategy": self.fusion,
                "bm25_weight": self.bm25_weight,
                "vector_weight": self.vector_weight,
            },
            "bm25": _hits_to_dict(self.bm25),
            "vector": _hits_to_dict(self.vector),
            "fused": _hits_to_dict(self.fused),
            "revalidation_rejected": self.revalidation_rejected,
            "rerank": {
                "enabled": self.rerank_enabled,
                "before": list(self.rerank_before),
                "after": list(self.rerank_after),
            },
            "results": _hits_to_dict(self.results),
        }


class RetrievalTraced(Protocol):
    async def retrieve_with_trace(
        self, ctx: DelegationContext, query: str, *, k: int | None = None
    ) -> tuple[Sequence[RetrievedChunk], RetrievalTrace]: ...


def _hits_to_dict(hits: Sequence[ScoredHit]) -> list[dict[str, object]]:
    return [hit.to_dict() for hit in hits]


def _time_to_dict(resolved: ResolvedTime) -> dict[str, str]:
    return {
        "expression": resolved.expression,
        "start": resolved.start.isoformat(),
        "end": resolved.end.isoformat(),
    }


async def diagnose_retrieval(
    service: RetrievalTraced,
    ctx: DelegationContext,
    question: str,
    *,
    now: datetime,
    history: Sequence[str] = (),
    k: int | None = None,
) -> dict[str, object]:
    """回放一次查询的完整链路：查询理解 → 改写 → 检索各段细节。"""
    understanding = understand_query(question, now=now, history=history)
    rewritten = rewrite_query(understanding.normalized, history=history)
    _, trace = await service.retrieve_with_trace(ctx, rewritten.rewritten, k=k)
    return {
        "query": {
            "original": question,
            "normalized": understanding.normalized,
            "intent": understanding.intent,
            "lang": understanding.lang,
            "time_expressions": [_time_to_dict(item) for item in understanding.time_expressions],
            "rewritten": rewritten.rewritten,
            "is_follow_up": rewritten.is_follow_up,
        },
        "retrieval": trace.to_dict(),
    }


__all__ = [
    "RetrievalTrace",
    "RetrievalTraced",
    "ScoredHit",
    "diagnose_retrieval",
]
