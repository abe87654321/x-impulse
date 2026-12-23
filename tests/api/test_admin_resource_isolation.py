"""管理面索引资源隔离策略 API（FR-16-05）。"""

from __future__ import annotations

import json

from kb.api.admin_resource_isolation import create_admin_resource_isolation_app
from kb.governance.resource_isolation import ResourceIsolationService
from kb.governance.settings_store import InMemorySettingsStore


async def _call(app, method, path, *, headers=None, body=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": b"",
        "headers": [
            (k.encode("latin-1"), v.encode("latin-1"))
            for k, v in (headers or {}).items()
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


async def test_admin_resource_isolation_get_and_put():
    app = create_admin_resource_isolation_app(
        ResourceIsolationService(InMemorySettingsStore())
    )
    status, payload = await _call(
        app, "GET", "/admin/settings/resource-isolation", headers=_headers()
    )
    assert status == 200
    assert payload["policy"]["enabled"] is False

    status, payload = await _call(
        app, "PUT", "/admin/settings/resource-isolation", headers=_headers(),
        body=json.dumps(
            {"enabled": True, "window_start": "02:00", "window_end": "05:00",
             "max_index_concurrency": 2, "query_reserved_capacity_pct": 25}
        ).encode(),
    )
    assert status == 200
    assert payload["policy"]["window_start"] == "02:00"
    assert payload["policy"]["max_index_concurrency"] == 2

    status, payload = await _call(
        app, "PUT", "/admin/settings/resource-isolation",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=b"{}",
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
    status, _ = await _call(app, "GET", "/admin/settings/resource-isolation")
    assert status == 401
