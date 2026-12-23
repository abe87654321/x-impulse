"""FR-07 用户端与接入渠道：Web 门户、开放检索/引用查询 API、IM webhook 适配。"""

from __future__ import annotations

import json

from kb.api.answer_access import AnswerAccessService, AnswerNotFound, PermissionDenied
from kb.api.app import create_app
from kb.api.channels import parse_channel_payload
from kb.api.chat_service import ChatResult, ChatStreamEvent
from kb.api.portal_ui import PORTAL_HTML
from kb.generation.citations import Answer
from kb.retrieval.diagnostics import RetrievalTrace


class _FakeChat:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str]] = []
        self.rate_limited = False

    async def ask(self, ctx, tenant_id, question, *, session_id=None, channel="api", history=()):
        del session_id, history
        self.calls.append((ctx.principal.id, tenant_id, question, channel))
        answer = Answer(
            text="回答。", sentences=(), citations=(), refused=False, refusal_reason=None
        )
        return ChatResult(
            session_id="sess_1", query_id="qry_1", answer_id="ans_1", answer=answer
        )

    async def ask_stream(
        self, ctx, tenant_id, question, *, session_id=None, channel="api", history=()
    ):
        del ctx, tenant_id, question, session_id, channel, history
        yield ChatStreamEvent(kind="done", session_id="s", query_id="q", answer_id="a")

    async def enforce_rate_limit(self, ctx, tenant_id, *, channel, session_id):
        del ctx, tenant_id, channel, session_id
        if self.rate_limited:
            from kb.governance.rate_limit import RateDecision, RateLimited

            raise RateLimited(
                RateDecision(
                    allowed=False, reason="per_user_qps", retry_after_seconds=1
                )
            )


class _FakeRetrieval:
    async def retrieve_with_trace(self, ctx, query, *, k=None):  # noqa: ANN001, ANN201
        del ctx, k
        from datetime import UTC, datetime

        from kb.retrieval.models import ChunkRecord, RetrievedChunk

        record = ChunkRecord(
            chunk_id="chk_1", doc_id="doc_1", tenant_id="t1", content="内容",
            chunk_version=1, chunk_content_hash="h", audience="internal_only",
            department=None, doc_type=None, effective_until=None, status="indexed",
            source_updated_at=datetime(2026, 12, 23, tzinfo=UTC), title="标题",
            seq=0, char_start=0, char_end=2,
        )
        trace = RetrievalTrace(
            query=query, cache_hit=False, fusion="weighted", bm25_weight=0.65,
            vector_weight=0.35, bm25=(), vector=(), fused=(), revalidation_rejected=0,
            rerank_enabled=False, rerank_before=(), rerank_after=(), results=(),
        )
        return [RetrievedChunk(record=record, score=0.9)], trace


class _FakeAnswerRepo:
    async def load_answer(self, tenant_id: str, answer_id: str):  # noqa: ANN201
        del tenant_id, answer_id
        return {
            "principal_id": "alice",
            "answer": {"answer_id": "ans_1", "text": "回答。"},
            "citations": [{"citation_id": "cit_1", "doc_id": "doc_1"}],
        }


async def _call(app, method, path, *, headers=None, body=b"", query=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query,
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
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, raw


async def test_portal_ui_is_served_and_covers_features():
    app = create_app(_FakeChat())  # type: ignore[arg-type]
    for path in ("/", "/portal"):
        status, raw = await _call(app, "GET", path)
        assert status == 200
        html = raw.decode("utf-8")
        assert "viewport" in html
        for marker in (
            "history", "favorite", "export", "lang", "/v1/ask",
            "/v1/history", "/v1/favorites",
        ):
            assert marker in html.lower()
    assert "viewport" in PORTAL_HTML


def test_parse_channel_payloads():
    wecom = parse_channel_payload("wecom", {"FromUserName": "u1", "Content": "年假？"})
    assert wecom.principal_id == "u1" and wecom.question == "年假？"
    ding = parse_channel_payload(
        "dingtalk", {"senderStaffId": "u2", "text": {"content": "报销？"}}
    )
    assert ding.principal_id == "u2" and ding.question == "报销？"
    slack = parse_channel_payload(
        "slack", {"event": {"user": "U3", "text": "制度？"}}
    )
    assert slack.principal_id == "U3" and slack.question == "制度？"


async def test_channel_webhook_routes_to_chat_service():
    chat = _FakeChat()
    app = create_app(chat)  # type: ignore[arg-type]
    status, raw = await _call(
        app,
        "POST",
        "/v1/channels/wecom/webhook",
        headers={"x-tenant-id": "t1"},
        body=json.dumps({"FromUserName": "u1", "Content": "年假？"}).encode(),
    )
    assert status == 200
    payload = json.loads(raw)
    assert payload["answer_id"] == "ans_1"
    assert chat.calls == [("u1", "t1", "年假？", "wecom")]

    status, _ = await _call(
        app, "POST", "/v1/channels/unknown/webhook", body=b"{}"
    )
    assert status == 404


async def test_open_retrieval_api_requires_identity_and_handles_rate_limit():
    chat = _FakeChat()
    app = create_app(chat, retrieval=_FakeRetrieval())  # type: ignore[arg-type]
    status, raw = await _call(
        app,
        "POST",
        "/v1/retrieval",
        headers={"x-principal-id": "alice"},
        body=json.dumps({"tenant_id": "t1", "question": "报销", "k": 5}).encode(),
    )
    assert status == 200
    payload = json.loads(raw)
    assert payload["results"][0]["chunk_id"] == "chk_1"

    status, _ = await _call(
        app, "POST", "/v1/retrieval", body=json.dumps({"tenant_id": "t1", "question": "q"}).encode()
    )
    assert status == 401
    chat.rate_limited = True
    status, _ = await _call(
        app,
        "POST",
        "/v1/retrieval",
        headers={"x-principal-id": "alice"},
        body=json.dumps({"tenant_id": "t1", "question": "q"}).encode(),
    )
    assert status == 429


async def test_answer_citation_lookup_enforces_owner_permission():
    service = AnswerAccessService(_FakeAnswerRepo())
    app = create_app(_FakeChat(), answer_access=service)  # type: ignore[arg-type]
    status, raw = await _call(
        app,
        "GET",
        "/v1/answers/ans_1",
        headers={"x-principal-id": "alice", "x-tenant-id": "t1"},
    )
    assert status == 200
    assert json.loads(raw)["citations"][0]["citation_id"] == "cit_1"
    status, _ = await _call(
        app,
        "GET",
        "/v1/answers/ans_1",
        headers={"x-principal-id": "bob", "x-tenant-id": "t1"},
    )
    assert status == 403
    assert AnswerNotFound and PermissionDenied
