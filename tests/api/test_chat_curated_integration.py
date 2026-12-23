"""FR-08-06 精选问答接入问答主链路（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kb.api.chat_service import ChatService
from kb.database import Database
from kb.generation.answer_service import AnswerResult, PreparedStream
from kb.generation.citations import Answer, BoundSentence, Citation
from kb.governance.curated_qa import CuratedQaService, PostgresCuratedQaRepository
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal

pytestmark = pytest.mark.integration

TENANT = "t_curated_chat_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM curated_qa WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed_tenant() -> None:
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'curated-chat') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )


def _ctx() -> DelegationContext:
    now = datetime.now(UTC)
    return DelegationContext(
        principal=Principal("user", "alice"),
        actor=None,
        scope=FULL_SCOPE,
        assurance_level="L2",
        expires_at=now + timedelta(minutes=5),
        evidence={},
    )


class _ForbiddenAnswers:
    def __init__(self) -> None:
        self.calls = 0

    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        self.calls += 1
        raise AssertionError("命中精选问答时不应走检索生成")

    async def prepare_stream(self, ctx, question):  # noqa: ANN001, ANN201
        self.calls += 1
        raise AssertionError("命中精选问答时不应走检索生成")


class _FallbackAnswers:
    def __init__(self) -> None:
        self.calls = 0

    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        self.calls += 1
        citation = Citation(
            sentence_index=0,
            chunk_id="chk_fallback",
            doc_id="doc_fallback",
            page_no=None,
            section_path=None,
            clause_no=None,
            char_start=None,
            char_end=None,
            chunk_content_hash="h",
            chunk_version="1",
            doc_version="1",
        )
        sentence = BoundSentence(sentence_index=0, text="检索答案。", citations=(citation,))
        answer = Answer(
            text="检索答案。",
            sentences=(sentence,),
            citations=(citation,),
            refused=False,
            refusal_reason=None,
        )
        return AnswerResult(answer=answer, evidence=())

    async def prepare_stream(self, ctx, question):  # noqa: ANN001, ANN201
        self.calls += 1
        raise AssertionError("本用例不测流式")

        return PreparedStream(evidence=(), events=None)  # pragma: no cover


def _qa_service() -> CuratedQaService:
    return CuratedQaService(PostgresCuratedQaRepository())


async def _create_active_qa(
    service: CuratedQaService,
    *,
    pattern: str,
    answer: str,
    effective_until: datetime | None = None,
) -> str:
    record = await service.create(
        TENANT,
        question_pattern=pattern,
        answer_text=answer,
        owner_id="hr",
        citations=[
            {
                "chunk_id": "",
                "doc_id": "doc_hr",
                "page_no": 1,
                "chunk_content_hash": "h_curated",
                "chunk_version": "1",
                "doc_version": "1",
            }
        ],
        effective_until=effective_until,
    )
    await service.review(TENANT, record.qa_id, "active")
    return record.qa_id


def test_chat_ask_uses_active_curated_qa_without_retrieval():
    _cleanup()
    _seed_tenant()
    try:
        service = _qa_service()
        asyncio.run(
            _create_active_qa(
                service,
                pattern="年假怎么请？",
                answer="在 OA 提交年假申请。",
            )
        )
        answers = _ForbiddenAnswers()
        chat = ChatService(answers, curated_qa=service)

        result = asyncio.run(chat.ask(_ctx(), TENANT, "年假怎么请？"))

        assert answers.calls == 0
        assert result.answer.refused is False
        assert result.answer.text == "在 OA 提交年假申请。"
        assert result.answer.citations[0].doc_id == "doc_hr"
        rows = Database().fetch(
            "SELECT doc_id FROM citations WHERE tenant_id = $1 AND answer_id = $2",
            TENANT,
            result.answer_id,
        )
        assert [row["doc_id"] for row in rows] == ["doc_hr"]
    finally:
        _cleanup()


def test_chat_stream_uses_active_curated_qa():
    _cleanup()
    _seed_tenant()
    try:
        service = _qa_service()
        asyncio.run(
            _create_active_qa(
                service,
                pattern="加班餐补？",
                answer="按 50 元标准补贴。",
            )
        )
        answers = _ForbiddenAnswers()
        chat = ChatService(answers, curated_qa=service)

        async def collect():
            return [event async for event in chat.ask_stream(_ctx(), TENANT, "加班餐补？")]

        events = asyncio.run(collect())

        assert answers.calls == 0
        assert [event.kind for event in events] == ["sentence", "done"]
        assert events[0].text == "按 50 元标准补贴。"
        assert events[1].refused is False
    finally:
        _cleanup()


def test_unapproved_or_expired_curated_qa_falls_back_to_retrieval():
    _cleanup()
    _seed_tenant()
    try:
        service = _qa_service()
        created = asyncio.run(
            service.create(
                TENANT,
                question_pattern="报销标准？",
                answer_text="精选答案。",
                owner_id="finance",
            )
        )
        assert created.review_state == "needs_review"
        asyncio.run(
            _create_active_qa(
                service,
                pattern="过期问题？",
                answer="过期答案。",
                effective_until=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        answers = _FallbackAnswers()
        chat = ChatService(answers, curated_qa=service)

        pending = asyncio.run(chat.ask(_ctx(), TENANT, "报销标准？"))
        expired = asyncio.run(chat.ask(_ctx(), TENANT, "过期问题？"))

        assert answers.calls == 2
        assert pending.answer.text == "检索答案。"
        assert expired.answer.text == "检索答案。"
    finally:
        _cleanup()
