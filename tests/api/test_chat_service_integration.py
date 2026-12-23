"""对话持久化与审计：会话/查询/答案/引用/哈希链。"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from kb.api.chat_service import ChatService
from kb.audit.writer import PostgresAuditStore
from kb.compliance.pii import subject_key
from kb.compliance.subject_index import PostgresSubjectIndexer
from kb.database import Database
from kb.generation.answer_service import AnswerResult, PreparedStream
from kb.generation.citations import Answer, BoundSentence, Citation, StreamEvent
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal
from kb.retrieval.models import RetrievedChunk
from tests.retrieval.fakes import make_record

pytestmark = pytest.mark.integration

TENANT = "t_api_it"
PHONE = "13800138000"
INDEX_PEPPER = "chat-index-pepper"


def _citation() -> Citation:
    return Citation(
        sentence_index=0,
        chunk_id="chk_api",
        doc_id="doc_api",
        page_no=1,
        section_path="A",
        clause_no="1",
        char_start=0,
        char_end=10,
        chunk_content_hash="hash",
        chunk_version="1",
        doc_version="1",
    )


def _answer() -> Answer:
    citation = _citation()
    sentence = BoundSentence(sentence_index=0, text="答案。", citations=(citation,))
    return Answer(
        text="答案。",
        sentences=(sentence,),
        citations=(citation,),
        refused=False,
        refusal_reason=None,
    )


def _evidence() -> tuple[RetrievedChunk, ...]:
    return (
        RetrievedChunk(
            record=make_record("chk_api", doc_id="doc_api", tenant_id=TENANT), score=1.0
        ),
    )


class _Answers:
    async def answer(self, ctx, question):  # noqa: ANN001, ANN201
        return _answer()

    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        return AnswerResult(answer=_answer(), evidence=_evidence())

    async def prepare_stream(self, ctx, question):  # noqa: ANN001, ANN201
        async def events():  # noqa: ANN202
            citation = _citation()
            yield StreamEvent(
                kind="sentence", text="答案。", sentence_index=0, citations=(citation,)
            )

        return PreparedStream(evidence=_evidence(), events=events())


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


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM audit_log WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM subject_index WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM chunks WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM documents WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sources WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed_chunk() -> None:
    db = Database()
    db.execute(
        "INSERT INTO sources (source_id, tenant_id, source_type, display_name) "
        f"VALUES ('src_api','{TENANT}','upload','api') ON CONFLICT (source_id) DO NOTHING"
    )
    db.execute(
        """
        INSERT INTO documents
            (doc_id, tenant_id, source_id, external_id, title, content_hash,
             parser_version, status)
        VALUES ('doc_api', $1, 'src_api', 'ext-api', 'doc', 'h', 'text-v1', 'indexed')
        ON CONFLICT (doc_id) DO NOTHING
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO chunks
            (chunk_id, tenant_id, doc_id, seq, content, content_hash, token_count,
             char_start, char_end, chunker_version)
        VALUES ('chk_api', $1, 'doc_api', 0, '内容', 'hash', 1, 0, 2, 'chunk-v1')
        ON CONFLICT (chunk_id) DO NOTHING
        """,
        TENANT,
    )


def test_chat_persists_and_audits_without_raw_text():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        service = ChatService(_Answers(), audit=PostgresAuditStore())
        result = asyncio.run(service.ask(_ctx(), TENANT, "报销标准是什么？", session_id="sess_api"))

        assert result.answer.text == "答案。"
        db = Database()
        session = db.fetch("SELECT session_id FROM sessions WHERE tenant_id = $1", TENANT)
        assert session[0]["session_id"] == "sess_api"
        query = db.fetch(
            "SELECT raw_text, text_hash, text_length FROM queries WHERE query_id = $1",
            result.query_id,
        )[0]
        assert query["raw_text"] is None
        assert query["text_hash"] == hashlib.sha256("报销标准是什么？".encode()).hexdigest()
        assert query["text_length"] == len("报销标准是什么？")
        answer = db.fetch(
            "SELECT refused, text FROM answers WHERE answer_id = $1", result.answer_id
        )[0]
        assert answer["refused"] is False
        citations = db.fetch(
            "SELECT chunk_id, chunk_content_hash, chunk_version, doc_version "
            "FROM citations WHERE answer_id = $1",
            result.answer_id,
        )
        assert citations == [
            {
                "chunk_id": "chk_api",
                "chunk_content_hash": "hash",
                "chunk_version": "1",
                "doc_version": "1",
            }
        ]
        logs = db.fetch(
            "SELECT category, prev_hash, row_hash, payload FROM audit_log "
            "WHERE tenant_id = $1 ORDER BY log_id",
            TENANT,
        )
        assert [row["category"] for row in logs] == ["query", "answer"]
        assert logs[0]["prev_hash"] is None
        assert logs[1]["prev_hash"] == logs[0]["row_hash"]
        assert "报销标准" not in json.dumps(logs, ensure_ascii=False, default=str)
    finally:
        _cleanup()


def test_chat_stream_persists_answer_and_ttft():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        service = ChatService(_Answers(), audit=PostgresAuditStore())

        async def collect():
            return [
                event
                async for event in service.ask_stream(
                    _ctx(), TENANT, "报销标准是什么？", session_id="sess_stream"
                )
            ]

        events = asyncio.run(collect())

        assert [event.kind for event in events] == ["sentence", "done"]
        assert events[1].refused is False
        answer_id = events[1].answer_id
        assert answer_id
        db = Database()
        answer = db.fetch(
            "SELECT text, refused, ttft_ms FROM answers WHERE answer_id = $1", answer_id
        )[0]
        assert answer["text"] == "答案。"
        assert answer["refused"] is False
        assert answer["ttft_ms"] is not None
        citations = db.fetch("SELECT chunk_id FROM citations WHERE answer_id = $1", answer_id)
        assert citations == [{"chunk_id": "chk_api"}]
    finally:
        _cleanup()


def _pii_answer() -> Answer:
    citation = _citation()
    sentence = BoundSentence(sentence_index=0, text=f"电话 {PHONE}。", citations=(citation,))
    return Answer(
        text=f"电话 {PHONE}。",
        sentences=(sentence,),
        citations=(citation,),
        refused=False,
        refusal_reason=None,
    )


class _PiiAnswers(_Answers):
    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        return AnswerResult(answer=_pii_answer(), evidence=_evidence())


class _RecordingAnswers(_Answers):
    def __init__(self) -> None:
        self.questions: list[str] = []

    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        self.questions.append(question)
        return AnswerResult(answer=_answer(), evidence=_evidence())


def test_chat_query_understanding_normalizes_and_records_anonymous_features():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    fixed_now = datetime(2026, 12, 23, 4, 0, tzinfo=UTC)
    try:
        answers = _RecordingAnswers()
        service = ChatService(answers, clock=lambda: fixed_now)
        result = asyncio.run(
            service.ask(_ctx(), TENANT, "最近30天的报销标准是什么？", session_id="sess_qu")
        )

        assert answers.questions == ["2026-11-24~2026-12-23的报销标准是什么？"]
        query = Database().fetch(
            "SELECT raw_text, rewritten_text, intent_class, lang FROM queries WHERE query_id = $1",
            result.query_id,
        )[0]
        assert query["raw_text"] is None
        assert query["rewritten_text"] is None
        assert query["intent_class"] == "fact"
        assert query["lang"] == "zh"
    finally:
        _cleanup()


def test_chat_rewrites_follow_up_with_supplied_history():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        answers = _RecordingAnswers()
        service = ChatService(answers)
        result = asyncio.run(
            service.ask(
                _ctx(),
                TENANT,
                "那国际差旅呢",
                session_id="sess_rewrite",
                history=["我们的报销标准是什么？"],
            )
        )

        assert answers.questions == ["国际差旅的报销标准是什么"]
        query = Database().fetch(
            "SELECT raw_text, rewritten_text FROM queries WHERE query_id = $1",
            result.query_id,
        )[0]
        assert query["raw_text"] is None
        assert query["rewritten_text"] is None
    finally:
        _cleanup()


def test_chat_expands_query_with_configured_glossary():
    from kb.retrieval.query_expansion import parse_glossary_json

    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        answers = _RecordingAnswers()
        glossary = parse_glossary_json('{"报销": ["费用报销"]}')
        service = ChatService(answers, glossary=glossary)
        asyncio.run(service.ask(_ctx(), TENANT, "报销标准是什么？", session_id="sess_glossary"))

        assert answers.questions == ["报销标准是什么？ 费用报销"]
    finally:
        _cleanup()


def test_chat_uses_managed_glossary_from_settings():
    from kb.governance.retrieval_settings import GLOSSARY_KEY, RetrievalSettingsService
    from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
    from kb.governance.settings_store import InMemorySettingsStore

    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        settings = RetrievalSettingsService(InMemorySettingsStore())
        asyncio.run(
            settings.update(
                [ROLE_SYSTEM_ADMIN],
                TENANT,
                {GLOSSARY_KEY: {"报销": ["费用报销"]}},
                updated_by="admin",
            )
        )
        answers = _RecordingAnswers()
        service = ChatService(answers, retrieval_settings=settings)
        asyncio.run(service.ask(_ctx(), TENANT, "报销标准是什么？", session_id="sess_glossary2"))

        assert answers.questions == ["报销标准是什么？ 费用报销"]
    finally:
        _cleanup()


def test_chat_retention_stores_raw_and_rewritten_text_when_enabled():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    fixed_now = datetime(2026, 12, 23, 4, 0, tzinfo=UTC)
    try:
        answers = _RecordingAnswers()
        service = ChatService(
            answers,
            audit=PostgresAuditStore(),
            clock=lambda: fixed_now,
            retain_raw_questions=True,
        )
        result = asyncio.run(
            service.ask(_ctx(), TENANT, "最近30天的报销标准是什么？", session_id="sess_keep")
        )

        assert answers.questions == ["2026-11-24~2026-12-23的报销标准是什么？"]
        query = Database().fetch(
            "SELECT raw_text, rewritten_text FROM queries WHERE query_id = $1",
            result.query_id,
        )[0]
        assert query["raw_text"] == "最近30天的报销标准是什么？"
        assert query["rewritten_text"] == "2026-11-24~2026-12-23的报销标准是什么？"
        logs = Database().fetch(
            "SELECT payload FROM audit_log WHERE tenant_id = $1 AND category = 'query'",
            TENANT,
        )
        assert '"raw_retained": true' in str(logs[-1]["payload"]).lower()
    finally:
        _cleanup()


def test_chat_loads_session_history_when_retention_enabled():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        answers = _RecordingAnswers()
        service = ChatService(answers, retain_raw_questions=True)

        async def two_turns():
            await service.ask(_ctx(), TENANT, "我们的报销标准是什么？", session_id="sess_mem")
            await asyncio.sleep(0.01)
            await service.ask(_ctx(), TENANT, "那国际差旅呢", session_id="sess_mem")

        asyncio.run(two_turns())

        assert answers.questions == [
            "我们的报销标准是什么？",
            "国际差旅的报销标准是什么",
        ]
    finally:
        _cleanup()


def test_chat_does_not_load_history_when_retention_disabled():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        answers = _RecordingAnswers()
        service = ChatService(answers)

        async def two_turns():
            await service.ask(_ctx(), TENANT, "我们的报销标准是什么？", session_id="sess_x")
            await service.ask(_ctx(), TENANT, "那国际差旅呢", session_id="sess_x")

        asyncio.run(two_turns())

        assert answers.questions == ["我们的报销标准是什么？", "那国际差旅呢"]
    finally:
        _cleanup()


def test_chat_retention_follows_managed_privacy_setting():
    from kb.governance.privacy_settings import PrivacySettingsService
    from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
    from kb.governance.settings_store import InMemorySettingsStore

    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        settings = PrivacySettingsService(InMemorySettingsStore())
        answers = _RecordingAnswers()
        service = ChatService(answers, privacy_settings=settings)

        async def run_turns():
            await settings.set_retain_raw_questions(
                [ROLE_SYSTEM_ADMIN], TENANT, enabled=True, updated_by="admin"
            )
            await service.ask(_ctx(), TENANT, "我们的报销标准是什么？", session_id="sess_priv")
            await asyncio.sleep(0.01)
            await settings.set_retain_raw_questions(
                [ROLE_SYSTEM_ADMIN], TENANT, enabled=False, updated_by="admin"
            )
            await service.ask(_ctx(), TENANT, "那国际差旅呢", session_id="sess_priv")

        asyncio.run(run_turns())

        assert answers.questions == [
            "我们的报销标准是什么？",
            "那国际差旅呢",
        ]
        rows = Database().fetch(
            "SELECT raw_text FROM queries WHERE tenant_id = $1 AND session_id = $2 "
            "ORDER BY created_at",
            TENANT,
            "sess_priv",
        )
        assert rows[0]["raw_text"] == "我们的报销标准是什么？"
        assert rows[1]["raw_text"] is None
    finally:
        _cleanup()


def test_chat_applies_managed_generation_params_online():
    from kb.generation.params import GenerationParams, current_generation_params
    from kb.governance.retrieval_settings import (
        GENERATION_MAX_TOKENS_KEY,
        GENERATION_TEMPERATURE_KEY,
        RetrievalSettingsService,
    )
    from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
    from kb.governance.settings_store import InMemorySettingsStore

    class _CapturingAnswers(_RecordingAnswers):
        def __init__(self) -> None:
            super().__init__()
            self.params: list[GenerationParams | None] = []

        async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
            self.params.append(current_generation_params())
            return await super().answer_with_evidence(ctx, question)

    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        settings = RetrievalSettingsService(InMemorySettingsStore())
        asyncio.run(
            settings.update(
                [ROLE_SYSTEM_ADMIN],
                TENANT,
                {GENERATION_TEMPERATURE_KEY: 0.4, GENERATION_MAX_TOKENS_KEY: 64},
                updated_by="admin",
            )
        )
        answers = _CapturingAnswers()
        service = ChatService(answers, retrieval_settings=settings)
        asyncio.run(service.ask(_ctx(), TENANT, "报销标准是什么？", session_id="sess_gen"))

        assert answers.params == [GenerationParams(temperature=0.4, max_tokens=64)]
    finally:
        _cleanup()


def test_chat_applies_content_safety_policy_and_audits_hits():
    from kb.governance.content_safety import ContentSafetyService
    from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
    from kb.governance.settings_store import InMemorySettingsStore

    citation = _citation()
    sentence = BoundSentence(sentence_index=0, text="报销密码是 123。", citations=(citation,))

    class _SensitiveAnswers(_Answers):
        async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
            return AnswerResult(
                answer=Answer(
                    text="报销密码是 123。",
                    sentences=(sentence,),
                    citations=(citation,),
                    refused=False,
                    refusal_reason=None,
                ),
                evidence=_evidence(),
            )

    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        settings = ContentSafetyService(InMemorySettingsStore())
        asyncio.run(
            settings.update_rules(
                [ROLE_SYSTEM_ADMIN],
                TENANT,
                [{"word": "报销", "strategy": "redact"}],
                updated_by="admin",
            )
        )
        service = ChatService(
            _SensitiveAnswers(), audit=PostgresAuditStore(), content_safety=settings
        )
        result = asyncio.run(
            service.ask(_ctx(), TENANT, "问题", session_id="sess_sensitive")
        )
        assert result.answer.text == "***密码是 123。"
        assert result.answer.refused is False

        asyncio.run(
            settings.update_rules(
                [ROLE_SYSTEM_ADMIN],
                TENANT,
                [{"word": "密码", "strategy": "refuse"}],
                updated_by="admin",
            )
        )
        refused = asyncio.run(
            service.ask(_ctx(), TENANT, "问题", session_id="sess_sensitive")
        )
        assert refused.answer.refused is True
        assert refused.answer.refusal_reason == "sensitive_content"
        assert refused.answer.citations == ()

        logs = Database().fetch(
            "SELECT payload FROM audit_log WHERE tenant_id = $1 AND category = 'answer' "
            "ORDER BY log_id",
            TENANT,
        )
        payloads = [json.dumps(row["payload"], ensure_ascii=False, default=str) for row in logs]
        assert "报销" in payloads[0]
        assert "密码" in payloads[1]
    finally:
        _cleanup()


def test_chat_indexes_answer_text_for_subject_deletion():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1,'api-test')", TENANT
    )
    _seed_chunk()
    try:
        indexer = PostgresSubjectIndexer(INDEX_PEPPER)
        service = ChatService(_PiiAnswers(), subject_indexer=indexer)

        result = asyncio.run(service.ask(_ctx(), TENANT, "联系方式？", session_id="sess_pii"))

        locations = asyncio.run(indexer.locations(TENANT, [subject_key(PHONE, INDEX_PEPPER)]))
        assert ("answer", result.answer_id) in locations
    finally:
        _cleanup()
