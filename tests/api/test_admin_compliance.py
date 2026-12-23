"""管理面生成式 AI 合规 API（FR-14）。"""

from __future__ import annotations

import json

from kb.api.admin_compliance import create_admin_compliance_app
from kb.governance.ai_compliance import AiComplianceService
from kb.governance.settings_store import InMemorySettingsStore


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
    base = {"x-principal-id": "admin", "x-roles": "system_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_compliance_settings_and_action():
    service = AiComplianceService(InMemorySettingsStore())
    app = create_admin_compliance_app(service)

    status, payload = await _call(app, "GET", "/admin/compliance/settings", headers=_headers())
    assert status == 200
    assert payload["forbidden_topics"] == []
    assert payload["aigc_label"]["enabled"] is False

    status, payload = await _call(
        app,
        "PUT",
        "/admin/compliance/forbidden-topics",
        headers=_headers(),
        body=json.dumps({"topics": ["医疗建议"]}).encode(),
    )
    assert status == 200
    assert payload["topics"] == ["医疗建议"]

    status, payload = await _call(
        app,
        "PUT",
        "/admin/compliance/aigc-label",
        headers=_headers(),
        body=json.dumps({"enabled": True, "text": "本回答由 AI 生成"}).encode(),
    )
    assert status == 200
    assert payload["aigc_label"] == {"enabled": True, "text": "本回答由 AI 生成"}

    status, payload = await _call(
        app,
        "PUT",
        "/admin/compliance/forbidden-topics",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=json.dumps({"topics": ["x"]}).encode(),
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"

    status, _ = await _call(app, "GET", "/admin/compliance/settings")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/compliance/settings", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
