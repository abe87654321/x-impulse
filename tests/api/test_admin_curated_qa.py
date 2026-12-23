"""管理面精选问答 API（FR-08-06）。"""

from __future__ import annotations

import json

from kb.api.admin_curated_qa import create_admin_curated_qa_app
from kb.governance.curated_qa import CuratedQaService, InMemoryCuratedQaRepository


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
    base = {"x-principal-id": "admin", "x-roles": "knowledge_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_curated_qa_crud_review_filter():
    app = create_admin_curated_qa_app(
        CuratedQaService(InMemoryCuratedQaRepository())
    )
    body = json.dumps(
        {
            "question_pattern": "加班餐补？",
            "answer_text": "按 50 元标准补贴。",
            "citations": [{"doc_id": "doc_1"}],
            "effective_until": "2027-01-01T00:00:00Z",
        }
    ).encode()
    status, payload = await _call(app, "POST", "/admin/curated-qa", headers=_headers(), body=body)
    assert status == 201
    qa_id = payload["qa"]["qa_id"]
    assert payload["qa"]["review_state"] == "needs_review"
    assert payload["qa"]["owner_id"] == "admin"

    status, payload = await _call(
        app, "GET", "/admin/curated-qa", headers=_headers(), query=b"review_state=needs_review"
    )
    assert status == 200
    assert [item["qa_id"] for item in payload["items"]] == [qa_id]

    status, payload = await _call(
        app,
        "POST",
        f"/admin/curated-qa/{qa_id}/review",
        headers=_headers(),
        body=json.dumps({"review_state": "active"}).encode(),
    )
    assert status == 200
    assert payload["qa"]["review_state"] == "active"

    status, payload = await _call(
        app,
        "PUT",
        f"/admin/curated-qa/{qa_id}",
        headers=_headers(),
        body=json.dumps({"answer_text": "按 60 元标准补贴。"}).encode(),
    )
    assert status == 200
    assert payload["qa"]["review_state"] == "needs_review"
    assert payload["qa"]["answer_text"] == "按 60 元标准补贴。"

    status, _ = await _call(app, "GET", "/admin/curated-qa/missing", headers=_headers())
    assert status == 404


async def test_admin_curated_qa_auth_and_agent_restrictions():
    app = create_admin_curated_qa_app(
        CuratedQaService(InMemoryCuratedQaRepository())
    )
    status, _ = await _call(app, "GET", "/admin/curated-qa")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/curated-qa", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    status, payload = await _call(
        app,
        "POST",
        "/admin/curated-qa",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=b"{}",
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
