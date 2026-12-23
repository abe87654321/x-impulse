"""管理面线上抽检 API（FR-10-04）。"""

from __future__ import annotations

import json

from kb.api.admin_review import create_admin_review_app
from kb.governance.online_review import (
    InMemoryOnlineReviewRepository,
    OnlineSamplingService,
)
from kb.governance.settings_store import InMemorySettingsStore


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
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload)


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "system_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_review_config_samples_and_review():
    service = OnlineSamplingService(
        InMemoryOnlineReviewRepository(), settings=InMemorySettingsStore()
    )
    app = create_admin_review_app(service)

    status, payload = await _call(
        app, "PUT", "/admin/review/config", headers=_headers(),
        body=json.dumps({"sample_rate": 1.0}).encode(),
    )
    assert status == 200
    assert payload["sample_rate"] == 1.0
    sample = await service.maybe_sample("t1", "qry_1", "ans_1")
    assert sample is not None

    status, payload = await _call(
        app, "GET", "/admin/review/samples", headers=_headers(), query=b"status=pending"
    )
    assert status == 200
    assert payload["samples"][0]["sample_id"] == sample.sample_id

    status, payload = await _call(
        app, "POST", f"/admin/review/samples/{sample.sample_id}/review",
        headers=_headers(**{"x-roles": "expert"}),
        body=json.dumps({"score": 5, "note": "好"}).encode(),
    )
    assert status == 200
    assert payload["sample"]["status"] == "reviewed"
    assert payload["sample"]["score"] == 5

    status, payload = await _call(
        app, "GET", "/admin/review/config", headers=_headers()
    )
    assert status == 200
    assert payload["sample_rate"] == 1.0

    status, payload = await _call(
        app, "PUT", "/admin/review/config",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=b'{"sample_rate": 0.5}',
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
    status, _ = await _call(app, "GET", "/admin/review/samples")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/review/samples",
        headers=_headers(**{"x-roles": "employee"}),
    )
    assert status == 403
