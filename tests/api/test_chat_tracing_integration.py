"""ChatService 全链路 trace 与结构化日志落库（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kb.api.chat_service import ChatService
from kb.database import Database
from kb.generation.answer_service import AnswerResult
from kb.generation.citations import Answer, BoundSentence, Citation
from kb.governance.tracing import InMemoryTraceStore, QueryTracer
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal

pytestmark = pytest.mark.integration

TENANT = "t_trace_chat_it"


class _Answers:
    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        citation = Citation(
            sentence_index=0, chunk_id="", doc_id="doc_x", page_no=None,
            section_path=None, clause_no=None, char_start=None, char_end=None,
            chunk_content_hash="h", chunk_version="1", doc_version="1",
        )
        answer = Answer(
            text="答案。",
            sentences=(BoundSentence(0, "答案。", (citation,)),),
            citations=(citation,),
            refused=False,
            refusal_reason=None,
        )
        return AnswerResult(answer=answer, evidence=())


def _ctx() -> DelegationContext:
    return DelegationContext(
        principal=Principal("user", "alice"),
        actor=None,
        scope=FULL_SCOPE,
        assurance_level="L2",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        evidence={},
    )


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def test_chat_ask_records_trace_spans():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'trace') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    try:
        store = InMemoryTraceStore()
        tracer = QueryTracer(store=store)
        service = ChatService(_Answers(), dsn=None, tracer=tracer)
        result = asyncio.run(service.ask(_ctx(), TENANT, "年假怎么请"))
        traces = list(store._traces.values())
        assert len(traces) == 1
        trace = traces[0]
        assert trace.trace_id.startswith("trc_")
        assert trace.query_id == result.query_id
        names = {span.name for span in trace.spans}
        assert {"rewrite", "retrieve_generate", "persist"} <= names
        assert trace.outcome == "answered"
        assert trace.source == "retrieval"
        assert trace.citation_count == 1
    finally:
        _cleanup()
