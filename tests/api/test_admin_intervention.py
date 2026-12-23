"""管理面人工干预 API（FR-14-07）。"""

from __future__ import annotations

import json

from kb.api.admin_intervention import create_admin_intervention_app
from kb.governance.human_intervention import (
    HumanInterventionService,
    InMemoryTakedownRepository,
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


async def test_admin_intervention_takedown_and_kill_switch():
    repo = InMemoryTakedownRepository()
    repo.add_answer("t1", "ans_1")
    app = create_admin_intervention_app(
        HumanInterventionService(repo, settings=InMemorySettingsStore())
    )
    status, payload = await _call(
        app,
        "POST",
        "/admin/intervention/answers/ans_1/takedown",
        headers=_headers(),
        body=json.dumps({"reason": "内容过期"}).encode(),
    )
    assert status == 200
    assert payload["takedown"]["answer_id"] == "ans_1"

    status, payload = await _call(
        app, "GET", "/admin/intervention/answers/takedowns", headers=_headers()
    )
    assert status == 200
    assert payload["takedowns"][0]["reason"] == "内容过期"

    status, payload = await _call(
        app,
        "PUT",
        "/admin/intervention/qa-kill-switches",
        headers=_headers(),
        body=json.dumps({"keyword": "医疗建议", "enabled": True, "reason": "停用"}).encode(),
    )
    assert status == 200
    assert payload["kill_switches"][0]["keyword"] == "医疗建议"

    status, _ = await _call(
        app,
        "POST",
        "/admin/intervention/answers/ans_1/takedown",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=json.dumps({"reason": "x"}).encode(),
    )
    assert status == 403
    status, _ = await _call(app, "GET", "/admin/intervention/answers/takedowns")
    assert status == 401
    status, _ = await _call(
        app,
        "GET",
        "/admin/intervention/answers/takedowns",
        headers=_headers(**{"x-roles": "employee"}),
    )
    assert status == 403
    status, _ = await _call(
        app,
        "POST",
        "/admin/intervention/answers/ans_missing/takedown",
        headers=_headers(),
        body=json.dumps({"reason": "x"}).encode(),
    )
    assert status == 404
