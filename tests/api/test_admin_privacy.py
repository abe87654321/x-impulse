"""管理面隐私设置 API：留存开关（FR-12-16）。"""

from __future__ import annotations

import json

from kb.api.admin_privacy import create_admin_privacy_app
from kb.governance.privacy_settings import PrivacySettingsService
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


async def test_privacy_api_requires_identity_and_tenant():
    app = create_admin_privacy_app(PrivacySettingsService(InMemorySettingsStore()))
    status, _ = await _call(app, "GET", "/admin/settings/privacy")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/settings/privacy", headers={"x-principal-id": "a"}
    )
    assert status == 400


async def test_privacy_api_toggles_retention_and_rejects_agent_and_non_admin():
    app = create_admin_privacy_app(PrivacySettingsService(InMemorySettingsStore()))
    body = json.dumps({"retain_raw_questions": True}).encode()

    status, payload = await _call(
        app, "PUT", "/admin/settings/privacy", headers=_headers(), body=body
    )
    assert status == 200
    assert payload == {"retain_raw_questions": True}

    status, payload = await _call(
        app, "GET", "/admin/settings/privacy", headers=_headers()
    )
    assert status == 200
    assert payload == {"retain_raw_questions": True}

    status, _ = await _call(
        app,
        "PUT",
        "/admin/settings/privacy",
        headers=_headers(**{"x-roles": "employee"}),
        body=body,
    )
    assert status == 403

    status, payload = await _call(
        app,
        "PUT",
        "/admin/settings/privacy",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=body,
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"

    bad = json.dumps({"retain_raw_questions": "yes"}).encode()
    status, _ = await _call(
        app, "PUT", "/admin/settings/privacy", headers=_headers(), body=bad
    )
    assert status == 400
