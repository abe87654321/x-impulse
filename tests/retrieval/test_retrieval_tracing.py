"""FR-15-02 检索内部召回/融合/二次校验/重排细粒度 span 与生成/引用 span。"""

from __future__ import annotations

from datetime import UTC, datetime

from kb.generation.answer_service import AnswerService
from kb.generation.citations import CitationBinder
from kb.governance.tracing import (
    QueryTrace,
    reset_current_trace,
    set_current_trace,
)
from kb.retrieval.models import RetrievedChunk
from kb.retrieval.retriever import Retriever
from tests.retrieval.fakes import (
    FakeBackend,
    FakeRepository,
    MapPermissions,
    make_ctx,
    make_record,
)


def _config(**kwargs):  # noqa: ANN001, ANN201
    from kb.retrieval.models import RetrievalConfig

    return RetrievalConfig(audience_allowlist=frozenset({"internal_only"}), **kwargs)


class _ReverseReranker:
    model_version = "reverse"

    async def rerank(self, query, candidates, *, limit):  # noqa: ANN001, ANN201
        ranked = sorted(candidates, key=lambda item: item.record.chunk_id, reverse=True)
        return ranked[:limit]


def _trace() -> QueryTrace:
    return QueryTrace(
        trace_id="trc_test",
        tenant_id="t1",
        query_id="qry_test",
        channel="web",
        principal_id="alice",
        actor_id=None,
        started_at=datetime(2026, 12, 23, tzinfo=UTC),
    )


async def test_retriever_emits_recall_fusion_revalidate_and_rerank_spans():
    records = [
        make_record("c_a", doc_id="doc_a"),
        make_record("c_b", doc_id="doc_b"),
        make_record("c_c", doc_id="doc_c"),
    ]
    perms = MapPermissions(
        {"alice": frozenset({"doc_a", "doc_b", "doc_c"})},
        denied_docs=frozenset({"doc_b"}),
    )
    retriever = Retriever(
        backend=FakeBackend(records),
        repository=FakeRepository(records),
        permissions=perms,
        config=_config(rerank_enabled=True, rerank_top_k=3),
        reranker=_ReverseReranker(),
    )
    trace = _trace()
    token = set_current_trace(trace)
    try:
        await retriever.retrieve_with_trace(make_ctx(), "q", tenant_id="t1")
    finally:
        reset_current_trace(token)
    names = {span.name for span in trace.spans}
    assert {
        "cache_lookup",
        "bm25_vector_recall",
        "fusion",
        "permission_revalidate",
        "rerank",
    } <= names


class _Retriever:
    async def search(self, ctx, query):  # noqa: ANN001, ANN201
        del ctx, query
        return (RetrievedChunk(record=make_record("c_a", doc_id="doc_a"), score=1.0),)


class _Generator:
    async def generate(self, question, evidence):  # noqa: ANN001, ANN201
        del question
        assert evidence
        return "答案。[1]"


async def test_answer_service_emits_retrieval_generation_and_citation_spans():
    service = AnswerService(_Retriever(), _Generator())
    trace = _trace()
    token = set_current_trace(trace)
    try:
        await service.answer_with_evidence(make_ctx(), "q")
    finally:
        reset_current_trace(token)
    names = {span.name for span in trace.spans}
    assert {"retrieval", "generation", "citation_binding"} <= names
    assert CitationBinder  # keep import used
