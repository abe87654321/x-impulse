"""FR-14 禁答话题 / AIGC 标识在问答主链路的生效与拦截申诉 API。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from kb.api.app import create_app
from kb.api.chat_service import ChatService
from kb.audit.writer import AuditEvent
from kb.database import Database
from kb.generation.answer_service import AnswerResult
from kb.generation.citations import Answer, BoundSentence, Citation
from kb.governance.ai_compliance import AiComplianceService
from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
from kb.governance.settings_store import InMemorySettingsStore
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal

pytestmark = pytest.mark.integration

TENANT = "t_ai_compliance_it"
LABEL = "本回答由 AI 生成，仅供参考。"


class _Audit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def append(self, event: AuditEvent, *, now=None):  # noqa: ANN001, ANN201
        del now
        self.events.append(event)
        return str(len(self.events))


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'compliance') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )


def _ctx() -> DelegationContext:
    return DelegationContext(
        principal=Principal("user", "alice"),
        actor=None,
        scope=FULL_SCOPE,
        assurance_level="L2",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        evidence={},
    )


class _ForbiddenAnswers:
    def __init__(self) -> None:
        self.calls = 0

    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        self.calls += 1
        raise AssertionError("禁答话题不应触发检索/生成")

    async def prepare_stream(self, ctx, question):  # noqa: ANN001, ANN201
        self.calls += 1
        raise AssertionError("禁答话题不应触发检索/生成")


class _NormalAnswers:
    def _answer(self) -> Answer:
        citation = Citation(
            sentence_index=0,
            chunk_id="",
            doc_id="doc_x",
            page_no=None,
            section_path=None,
            clause_no=None,
            char_start=None,
            char_end=None,
            chunk_content_hash="h",
            chunk_version="1",
            doc_version="1",
        )
        return Answer(
            text="答案。",
            sentences=(BoundSentence(0, "答案。", (citation,)),),
            citations=(citation,),
            refused=False,
            refusal_reason=None,
        )

    async def answer_with_evidence(self, ctx, question):  # noqa: ANN001, ANN201
        return AnswerResult(answer=self._answer(), evidence=())

    async def prepare_stream(self, ctx, question):  # noqa: ANN001, ANN201
        from kb.generation.answer_service import PreparedStream
        from kb.generation.citations import StreamEvent

        async def events():  # noqa: ANN202
            answer = self._answer()
            yield StreamEvent(
                kind="sentence",
                text="答案。",
                sentence_index=0,
                citations=answer.citations,
            )

        return PreparedStream(evidence=(), events=events())


def _service(store: InMemorySettingsStore, audit: _Audit, answers) -> ChatService:  # noqa: ANN001
    compliance = AiComplianceService(store, audit=audit)
    return ChatService(answers, audit=audit, ai_compliance=compliance)


def test_forbidden_topic_blocks_ask_and_stream_with_audit():
    _cleanup()
    _seed()
    try:
        store = InMemorySettingsStore()
        audit = _Audit()
        service = _service(store, audit, _ForbiddenAnswers())
        asyncio.run(
            service._ai_compliance.update_topics(  # type: ignore[union-attr]
                [ROLE_SYSTEM_ADMIN], TENANT, ["医疗建议"], updated_by="admin"
            )
        )
        answers = service._answers
        result = asyncio.run(service.ask(_ctx(), TENANT, "给我医疗建议"))
        assert result.answer.refused is True
        assert result.answer.refusal_reason == "forbidden_topic"
        assert answers.calls == 0  # type: ignore[attr-defined]
        assert any(
            event.category == "security"
            and event.action == "forbidden_topic_blocked"
            and event.target_id == result.query_id
            for event in audit.events
        )

        async def collect():  # noqa: ANN202
            return [
                event
                async for event in service.ask_stream(_ctx(), TENANT, "再来点医疗建议")
            ]

        events = asyncio.run(collect())
        assert [event.kind for event in events] == ["refusal", "done"]
        assert events[-1].refused is True
    finally:
        _cleanup()


def test_aigc_label_appended_when_enabled():
    _cleanup()
    _seed()
    try:
        store = InMemorySettingsStore()
        audit = _Audit()
        service = _service(store, audit, _NormalAnswers())
        asyncio.run(
            service._ai_compliance.update_aigc_label(  # type: ignore[union-attr]
                [ROLE_SYSTEM_ADMIN],
                TENANT,
                enabled=True,
                text=LABEL,
                updated_by="admin",
            )
        )
        result = asyncio.run(service.ask(_ctx(), TENANT, "年假怎么请"))
        assert result.answer.text.endswith(LABEL)

        async def collect():  # noqa: ANN202
            return [
                event async for event in service.ask_stream(_ctx(), TENANT, "年假怎么请")
            ]

        events = asyncio.run(collect())
        assert any(event.kind == "sentence" and event.text == LABEL for event in events)
        assert events[-1].kind == "done"
    finally:
        _cleanup()


async def _call_app(app, method, path, *, headers=None, body=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": b"",
        "headers": [
            (key.encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload)


def test_interception_appeal_endpoint_records_audit():
    audit = _Audit()
    compliance = AiComplianceService(InMemorySettingsStore(), audit=audit)
    app = create_app(object(), ai_compliance=compliance)  # type: ignore[arg-type]

    status, payload = asyncio.run(
        _call_app(
            app,
            "POST",
            "/v1/interception-appeals",
            headers={"x-principal-id": "alice"},
            body=json.dumps(
                {"tenant_id": "t1", "query_id": "qry_1", "reason": "正常业务问题"}
            ).encode(),
        )
    )
    assert status == 200
    assert payload == {"status": "recorded"}
    assert audit.events[-1].action == "interception_appeal"

    status, _ = asyncio.run(_call_app(app, "POST", "/v1/interception-appeals", body=b"{}"))
    assert status == 401
    status, _ = asyncio.run(
        _call_app(
            app,
            "POST",
            "/v1/interception-appeals",
            headers={"x-principal-id": "alice"},
            body=json.dumps({"tenant_id": "t1", "query_id": "q1", "reason": ""}).encode(),
        )
    )
    assert status == 400


def test_emergency_qa_kill_switch_blocks_ask_and_stream():
    from kb.governance.human_intervention import (
        HumanInterventionService,
        InMemoryTakedownRepository,
    )

    _cleanup()
    _seed()
    try:
        store = InMemorySettingsStore()
        audit = _Audit()
        answers = _ForbiddenAnswers()
        intervention = HumanInterventionService(
            InMemoryTakedownRepository(), settings=store, audit=audit
        )
        asyncio.run(
            intervention.set_kill_switch(
                TENANT,
                "医疗建议",
                enabled=True,
                reason="合规紧急停用",
                actor_id="admin",
                roles=[ROLE_SYSTEM_ADMIN],
            )
        )
        service = ChatService(answers, audit=audit, human_intervention=intervention)
        result = asyncio.run(service.ask(_ctx(), TENANT, "请给医疗建议"))
        assert result.answer.refused is True
        assert result.answer.refusal_reason == "qa_disabled"
        assert answers.calls == 0
        assert any(
            event.action == "qa_class_disabled_blocked" and event.target_id == result.query_id
            for event in audit.events
        )

        async def collect():  # noqa: ANN202
            return [e async for e in service.ask_stream(_ctx(), TENANT, "医疗建议？")]

        events = asyncio.run(collect())
        assert [e.kind for e in events] == ["refusal", "done"]
        assert events[-1].refused is True
    finally:
        _cleanup()
