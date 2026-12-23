"""管理面备案适用性/材料 API（FR-14-01/02）。"""

from __future__ import annotations

import json

from kb.api.admin_filing import create_admin_filing_app
from kb.governance.ai_filing import (
    AiFilingService,
    FilingSourceRecord,
    InMemoryFilingSourceRepository,
)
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


async def test_admin_filing_report_and_profile_update():
    repo = InMemoryFilingSourceRepository()
    repo.add(
        FilingSourceRecord(
            source_id="src_1", display_name="制度库", authorization_basis="授权书",
            usage_scope="内部", audience="internal_only", status="active",
        )
    )
    app = create_admin_filing_app(
        AiFilingService(InMemorySettingsStore(), repo)
    )
    status, payload = await _call(app, "GET", "/admin/compliance/filing", headers=_headers())
    assert status == 200
    assert payload["assessment"]["applicability"] == "likely_not_applicable"
    assert payload["materials"]["sources"][0]["source_id"] == "src_1"

    status, payload = await _call(
        app,
        "PUT",
        "/admin/compliance/filing/profile",
        headers=_headers(),
        body=json.dumps(
            {"public_facing": True, "public_opinion_attributes": True,
             "model_names": ["m1"]}
        ).encode(),
    )
    assert status == 200
    assert payload["assessment"]["applicability"] == "likely_applicable"
    assert payload["profile"]["model_names"] == ["m1"]

    status, payload = await _call(
        app,
        "PUT",
        "/admin/compliance/filing/profile",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=b"{}",
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
    status, _ = await _call(app, "GET", "/admin/compliance/filing")
    assert status == 401
    status, _ = await _call(
        app,
        "GET",
        "/admin/compliance/filing",
        headers=_headers(**{"x-roles": "employee"}),
    )
    assert status == 403
