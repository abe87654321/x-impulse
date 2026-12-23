"""FR-07 剩余：服务端历史/收藏、坐席侧边栏、渠道主动回推、会话导出。"""

from __future__ import annotations

import json

from kb.api.app import create_app
from kb.api.channel_outbound import (
    DingTalkSender,
    SlackSender,
    WeComSender,
    build_channel_senders_from_env,
)
from kb.api.chat_service import ChatResult, ChatStreamEvent
from kb.api.session_export import (
    PermissionDenied,
    SessionExportService,
    SessionNotFound,
)
from kb.api.user_library import (
    InMemoryUserLibraryRepository,
    UserLibraryService,
)
from kb.generation.citations import Answer


class _FakeChat:
    async def ask(self, ctx, tenant_id, question, *, session_id=None, channel="api", history=()):
        del ctx, tenant_id, question, session_id, channel, history
        return ChatResult(
            session_id="sess_1", query_id="qry_1", answer_id="ans_1",
            answer=Answer(text="回答。", sentences=(), citations=(), refused=False,
                          refusal_reason=None),
        )

    async def ask_stream(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        del args, kwargs
        yield ChatStreamEvent(kind="done")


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


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "alice", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_favorites_and_history_endpoints():
    repo = InMemoryUserLibraryRepository()
    repo.add_answer("t1", "ans_1", owner="alice", answer_text="回答。", query_id="qry_1")
    repo.add_history("t1", "alice", {
        "query_id": "qry_1", "answer_id": "ans_1", "raw_text": None,
        "answer_text": "回答。", "refused": False, "created_at": "2026-12-23T00:00:00+00:00",
    })
    app = create_app(_FakeChat(), user_library=UserLibraryService(repo))  # type: ignore[arg-type]

    status, raw = await _call(
        app, "POST", "/v1/favorites", headers=_headers(),
        body=json.dumps({"tenant_id": "t1", "answer_id": "ans_1"}).encode(),
    )
    assert status == 200
    assert json.loads(raw)["favorite"]["answer_id"] == "ans_1"
    status, raw = await _call(app, "GET", "/v1/favorites", headers=_headers())
    assert status == 200
    assert json.loads(raw)["favorites"][0]["answer_id"] == "ans_1"
    status, raw = await _call(
        app, "GET", "/v1/history", headers=_headers()
    )
    assert status == 200
    assert json.loads(raw)["history"][0]["query_id"] == "qry_1"
    status, raw = await _call(
        app, "DELETE", "/v1/favorites/ans_1", headers=_headers()
    )
    assert status == 200
    assert json.loads(raw)["deleted"] is True
    status, payload = await _call(
        app, "POST", "/v1/favorites", headers=_headers(**{"x-principal-id": "bob"}),
        body=json.dumps({"tenant_id": "t1", "answer_id": "ans_1"}).encode(),
    )
    assert status == 403
    assert json.loads(payload)["error"] == "forbidden"


async def test_sidebar_ui_served():
    app = create_app(_FakeChat())  # type: ignore[arg-type]
    status, raw = await _call(app, "GET", "/sidebar")
    assert status == 200
    html = raw.decode("utf-8")
    assert "sidebar" in html.lower()
    assert "/v1/ask" in html


class _Transport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict, dict]] = []

    def post_json(self, url: str, payload: dict, headers: dict) -> None:
        self.calls.append((url, payload, headers))


def test_channel_outbound_senders_and_env_factory():
    transport = _Transport()
    WeComSender(transport, webhook_url="http://wecom/hook").send("u1", "你好")
    assert transport.calls[-1][1]["msgtype"] == "text"
    DingTalkSender(transport, webhook_url="http://ding/hook").send("u2", "你好")
    assert transport.calls[-1][1]["text"]["content"] == "你好"
    SlackSender(transport, token="xoxb-test").send("U3", "你好")
    assert transport.calls[-1][0].endswith("/api/chat.postMessage")
    assert transport.calls[-1][1]["channel"] == "U3"
    assert transport.calls[-1][2]["Authorization"] == "Bearer xoxb-test"

    senders = build_channel_senders_from_env(
        {"KB_WECOM_WEBHOOK_URL": "http://w", "KB_DINGTALK_WEBHOOK_URL": "http://d",
         "KB_SLACK_BOT_TOKEN": "t"}
    )
    assert set(senders) == {"wecom", "dingtalk", "slack"}
    assert build_channel_senders_from_env({}) == {}


async def test_webhook_uses_configured_outbound_sender():
    class _Sender:
        def __init__(self) -> None:
            self.sent: list[tuple[str, str]] = []

        def send(self, principal_id: str, text: str) -> None:
            self.sent.append((principal_id, text))

    sender = _Sender()
    app = create_app(
        _FakeChat(), channel_senders={"wecom": sender}  # type: ignore[arg-type]
    )
    status, raw = await _call(
        app, "POST", "/v1/channels/wecom/webhook",
        headers={"x-tenant-id": "t1"},
        body=json.dumps({"FromUserName": "u1", "Content": "年假？"}).encode(),
    )
    assert status == 200
    payload = json.loads(raw)
    assert payload["reply_sent"] is True
    assert sender.sent == [("u1", "回答。")]

    app2 = create_app(_FakeChat())  # type: ignore[arg-type]
    status, raw = await _call(
        app2, "POST", "/v1/channels/wecom/webhook",
        headers={"x-tenant-id": "t1"},
        body=json.dumps({"FromUserName": "u1", "Content": "年假？"}).encode(),
    )
    assert status == 200
    assert json.loads(raw)["reply_sent"] is False


class _ExportRepo:
    async def load_session(self, tenant_id: str, session_id: str):  # noqa: ANN201
        del tenant_id
        if session_id == "sess_missing":
            return None
        return {
            "principal_id": "alice",
            "queries": [
                {"question": "年假怎么请？", "answer": "OA 申请", "refused": False,
                 "citations": [{"doc_id": "doc_1"}]}
            ],
        }


async def test_session_export_markdown_html_and_permission():
    service = SessionExportService(_ExportRepo())
    app = create_app(_FakeChat(), session_export=service)  # type: ignore[arg-type]
    status, raw = await _call(
        app, "GET", "/v1/sessions/sess_1/export",
        headers=_headers(), query=b"format=markdown",
    )
    assert status == 200
    text = raw.decode("utf-8")
    assert "年假怎么请？" in text and "OA 申请" in text and "doc_1" in text

    status, raw = await _call(
        app, "GET", "/v1/sessions/sess_1/export",
        headers=_headers(), query=b"format=html",
    )
    assert status == 200
    assert b"<html" in raw.lower()

    status, _ = await _call(
        app, "GET", "/v1/sessions/sess_1/export",
        headers=_headers(**{"x-principal-id": "bob"}),
    )
    assert status == 403
    status, _ = await _call(
        app, "GET", "/v1/sessions/sess_missing/export",
        headers=_headers(), query=b"format=markdown",
    )
    assert status == 404
    assert SessionNotFound and PermissionDenied
