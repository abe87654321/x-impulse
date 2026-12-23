"""FR-04-12 检索诊断：查询改写、两路召回明细、重排前后排序可回放。"""

from __future__ import annotations

import json

from kb.retrieval.diagnostics import diagnose_retrieval
from kb.retrieval.models import RetrievalConfig
from kb.retrieval.retriever import Retriever
from tests.retrieval.fakes import (
    NOW,
    FakeBackend,
    FakeRepository,
    MapPermissions,
    make_ctx,
    make_record,
)


def _config(**kwargs) -> RetrievalConfig:
    return RetrievalConfig(audience_allowlist=frozenset({"internal_only"}), **kwargs)


def _retriever(records, permissions, *, config=None, reranker=None) -> Retriever:
    return Retriever(
        backend=FakeBackend(records),
        repository=FakeRepository(records),
        permissions=permissions,
        config=config or _config(),
        reranker=reranker,
    )


class _ReverseReranker:
    model_version = "reverse"

    async def rerank(self, query, candidates, *, limit):  # noqa: ANN001, ANN201
        ranked = sorted(candidates, key=lambda item: item.record.chunk_id, reverse=True)
        return ranked[:limit]


class _TracedService:
    def __init__(self, retriever: Retriever, tenant_id: str = "t1") -> None:
        self._retriever = retriever
        self._tenant_id = tenant_id

    async def retrieve_with_trace(self, ctx, query, *, k=None):  # noqa: ANN001, ANN201
        return await self._retriever.retrieve_with_trace(
            ctx, query, tenant_id=self._tenant_id, k=k
        )


async def test_trace_captures_legs_fusion_revalidation_and_cache():
    records = [
        make_record("c_a", doc_id="doc_a"),
        make_record("c_b", doc_id="doc_b"),
        make_record("c_c", doc_id="doc_c"),
    ]
    perms = MapPermissions(
        {"alice": frozenset({"doc_a", "doc_b", "doc_c"})},
        denied_docs=frozenset({"doc_b"}),
    )
    retriever = _retriever(records, perms)
    backend = retriever._backend  # type: ignore[attr-defined]

    results, trace = await retriever.retrieve_with_trace(make_ctx(), "q", tenant_id="t1")

    assert [item.record.chunk_id for item in results] == ["c_a", "c_c"]
    assert trace.cache_hit is False
    assert [(hit.chunk_id, hit.doc_id, hit.score) for hit in trace.bm25] == [
        ("c_a", "doc_a", 1.0),
        ("c_b", "doc_b", 1.0),
        ("c_c", "doc_c", 1.0),
    ]
    assert [hit.chunk_id for hit in trace.vector] == ["c_a", "c_b", "c_c"]
    assert [(hit.chunk_id, hit.score) for hit in trace.fused] == [
        ("c_a", 1.0),
        ("c_b", 1.0),
        ("c_c", 1.0),
    ]
    assert trace.revalidation_rejected == 1
    assert trace.rerank_enabled is False
    assert trace.rerank_before == ("c_a", "c_c")
    assert trace.rerank_after == ("c_a", "c_c")
    assert [hit.chunk_id for hit in trace.results] == ["c_a", "c_c"]
    json.dumps(trace.to_dict())

    _, cached_trace = await retriever.retrieve_with_trace(make_ctx(), "q", tenant_id="t1")

    assert backend.calls == 1
    assert cached_trace.cache_hit is True
    assert cached_trace.bm25 == ()
    assert cached_trace.vector == ()
    assert [hit.chunk_id for hit in cached_trace.fused] == ["c_a", "c_b", "c_c"]
    assert cached_trace.revalidation_rejected == 1
    assert cached_trace.rerank_after == ("c_a", "c_c")


async def test_trace_exposes_rerank_before_and_after_order():
    records = [make_record("c_a"), make_record("c_b"), make_record("c_c")]
    perms = MapPermissions(
        {"alice": frozenset({f"doc_{c}" for c in ("c_a", "c_b", "c_c")})}
    )
    retriever = _retriever(
        records,
        perms,
        config=_config(top_k=2, rerank_enabled=True, rerank_top_k=5),
        reranker=_ReverseReranker(),
    )

    results, trace = await retriever.retrieve_with_trace(make_ctx(), "q", tenant_id="t1")

    assert [item.record.chunk_id for item in results] == ["c_c", "c_b"]
    assert trace.rerank_enabled is True
    assert trace.rerank_before == ("c_a", "c_b", "c_c")
    assert trace.rerank_after == ("c_c", "c_b")
    assert [hit.chunk_id for hit in trace.results] == ["c_c", "c_b"]


async def test_diagnose_retrieval_combines_query_rewrite_and_retrieval_trace():
    records = [make_record("c_a", doc_id="doc_a")]
    perms = MapPermissions({"alice": frozenset({"doc_a"})})
    retriever = _retriever(records, perms)
    service = _TracedService(retriever)

    payload = await diagnose_retrieval(
        service,
        make_ctx(),
        "那国际差旅呢",
        now=NOW,
        history=["我们的报销标准是什么？"],
    )

    assert payload["query"]["original"] == "那国际差旅呢"
    assert payload["query"]["normalized"] == "那国际差旅呢"
    assert payload["query"]["rewritten"] == "国际差旅的报销标准是什么"
    assert payload["query"]["is_follow_up"] is True
    assert payload["query"]["intent"] == "fact"
    assert payload["query"]["lang"] == "zh"
    assert payload["retrieval"]["query"] == "国际差旅的报销标准是什么"
    assert [hit["chunk_id"] for hit in payload["retrieval"]["results"]] == ["c_a"]
    json.dumps(payload)
