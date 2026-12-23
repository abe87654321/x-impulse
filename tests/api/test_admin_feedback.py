"""管理面反馈处理 API（FR-08-07）。"""

from __future__ import annotations

import json

from kb.api.admin_feedback import create_admin_feedback_app
from kb.governance.feedback import FeedbackService, InMemoryFeedbackRepository


async def _call(app, method, path, *, headers=None, body=b""):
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


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "knowledge_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


def _app() -> tuple[object, str]:
    repo = InMemoryFeedbackRepository()
    repo.add_answer("t1", "ans_1")
    service = FeedbackService(repo)
    return create_admin_feedback_app(service), "fb_1"


async def test_admin_feedback_workflow():
    app, _ = _app()
    repo = InMemoryFeedbackRepository()
    repo.add_answer("t1", "ans_1")
    service = FeedbackService(repo)
    app = create_admin_feedback_app(service)
    record = await service.submit("t1", "ans_1", "alice", -1, "答案不对")

    status, payload = await _call(app, "GET", "/admin/feedback", headers=_headers())
    assert status == 200
    assert [item["feedback_id"] for item in payload["feedback"]] == [record.feedback_id]

    status, payload = await _call(
        app,
        "POST",
        f"/admin/feedback/{record.feedback_id}/assign",
        headers=_headers(**{"x-roles": "expert"}),
        body=json.dumps({"expert_id": "expert_1"}).encode(),
    )
    assert status == 200
    assert payload["feedback"]["status"] == "assigned"

    status, payload = await _call(
        app,
        "POST",
        f"/admin/feedback/{record.feedback_id}/resolve",
        headers=_headers(**{"x-roles": "expert"}),
        body=json.dumps({"resolution_note": "已补充"}).encode(),
    )
    assert status == 200
    assert payload["feedback"]["status"] == "resolved"

    status, payload = await _call(
        app,
        "POST",
        f"/admin/feedback/{record.feedback_id}/assign",
        headers=_headers(),
        body=json.dumps({"expert_id": "expert_2"}).encode(),
    )
    assert status == 409

    status, _ = await _call(app, "GET", "/admin/feedback/missing", headers=_headers())
    assert status == 404


async def test_admin_feedback_auth_and_agent_restrictions():
    app, _ = _app()
    status, _ = await _call(app, "GET", "/admin/feedback")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/feedback", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    status, payload = await _call(
        app,
        "POST",
        "/admin/feedback/fb_1/assign",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=json.dumps({"expert_id": "e"}).encode(),
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
