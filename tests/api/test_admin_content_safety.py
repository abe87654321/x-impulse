"""管理面敏感词 API（FR-08-05）。"""

from __future__ import annotations

import json

from kb.api.admin_content_safety import create_admin_content_safety_app
from kb.governance.content_safety import ContentSafetyService
from kb.governance.settings_store import InMemorySettingsStore


async def _call(app, method, path, *, headers=None, body=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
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


async def test_content_safety_api_round_trip_and_guards():
    service = ContentSafetyService(InMemorySettingsStore())
    app = create_admin_content_safety_app(service)
    body = json.dumps(
        {"rules": [{"word": "机密", "strategy": "redact"}]}
    ).encode()

    status, _ = await _call(app, "GET", "/admin/settings/content-safety")
    assert status == 401

    status, payload = await _call(
        app, "PUT", "/admin/settings/content-safety", headers=_headers(), body=body
    )
    assert status == 200
    assert payload["rules"] == [{"word": "机密", "strategy": "redact"}]

    status, payload = await _call(
        app, "GET", "/admin/settings/content-safety", headers=_headers()
    )
    assert status == 200
    assert payload["rules"] == [{"word": "机密", "strategy": "redact"}]

    status, _ = await _call(
        app,
        "PUT",
        "/admin/settings/content-safety",
        headers=_headers(**{"x-roles": "employee"}),
        body=body,
    )
    assert status == 403

    status, payload = await _call(
        app,
        "PUT",
        "/admin/settings/content-safety",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=body,
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"

    bad = json.dumps({"rules": [{"word": "x", "strategy": "bad"}]}).encode()
    status, _ = await _call(
        app, "PUT", "/admin/settings/content-safety", headers=_headers(), body=bad
    )
    assert status == 400
