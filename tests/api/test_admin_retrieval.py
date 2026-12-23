"""管理面检索设置 API：权威文档标记（FR-04-11）与参数调优（FR-04-13）。"""

from __future__ import annotations

import json

from kb.api.admin_retrieval import create_admin_retrieval_app
from kb.governance.retrieval_settings import (
    AUTHORITATIVE_DOCS_KEY,
    RetrievalSettingsService,
)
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
    base = {"x-principal-id": "alice", "x-roles": "system_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_retrieval_requires_identity_and_tenant():
    app = create_admin_retrieval_app(RetrievalSettingsService(InMemorySettingsStore()))
    status, payload = await _call(app, "GET", "/admin/settings/retrieval")
    assert status == 401

    status, payload = await _call(
        app, "GET", "/admin/settings/retrieval", headers={"x-principal-id": "alice"}
    )
    assert status == 400


async def test_admin_retrieval_marks_authoritative_documents_and_reads_them():
    service = RetrievalSettingsService(InMemorySettingsStore())
    app = create_admin_retrieval_app(service)
    body = json.dumps({"updates": {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}}).encode()

    status, payload = await _call(
        app,
        "PUT",
        "/admin/settings/retrieval",
        headers=_headers(),
        body=body,
    )
    assert status == 200
    assert payload["values"] == {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}

    status, payload = await _call(app, "GET", "/admin/settings/retrieval", headers=_headers())
    assert status == 200
    assert payload["values"] == {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}


async def test_admin_retrieval_updates_tuning_parameters():
    service = RetrievalSettingsService(InMemorySettingsStore())
    app = create_admin_retrieval_app(service)
    body = json.dumps(
        {
            "updates": {
                "retrieval.bm25_weight": 0.7,
                "retrieval.vector_weight": 0.3,
                "retrieval.top_k": 5,
                "retrieval.min_score": 0.1,
            }
        }
    ).encode()

    status, payload = await _call(
        app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=body
    )
    assert status == 200
    assert payload["values"]["retrieval.top_k"] == 5
    assert payload["values"]["retrieval.bm25_weight"] == 0.7

    bad = json.dumps({"updates": {"retrieval.top_k": 0}}).encode()
    status, _ = await _call(app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=bad)
    assert status == 400


async def test_admin_retrieval_updates_glossary():
    service = RetrievalSettingsService(InMemorySettingsStore())
    app = create_admin_retrieval_app(service)
    body = json.dumps({"updates": {"retrieval.term_glossary": {"报销": ["费用报销"]}}}).encode()

    status, payload = await _call(
        app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=body
    )
    assert status == 200
    assert payload["values"]["retrieval.term_glossary"] == {"报销": ["费用报销"]}

    status, payload = await _call(app, "GET", "/admin/settings/retrieval", headers=_headers())
    assert status == 200
    assert payload["values"]["retrieval.term_glossary"] == {"报销": ["费用报销"]}


async def test_admin_retrieval_staged_rollout_promote_and_discard():
    service = RetrievalSettingsService(InMemorySettingsStore())
    app = create_admin_retrieval_app(service)
    body = json.dumps({"updates": {"retrieval.top_k": 20}, "rollout_percent": 10}).encode()

    status, payload = await _call(
        app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=body
    )
    assert status == 200
    assert payload["values"] == {}

    status, payload = await _call(app, "GET", "/admin/settings/retrieval", headers=_headers())
    assert status == 200
    assert payload["staged"] == {"percent": 10, "values": {"retrieval.top_k": 20}}

    status, payload = await _call(
        app, "POST", "/admin/settings/retrieval/promote", headers=_headers()
    )
    assert status == 200
    assert payload["values"]["retrieval.top_k"] == 20

    status, _ = await _call(app, "POST", "/admin/settings/retrieval/promote", headers=_headers())
    assert status == 400


async def test_admin_retrieval_serves_visual_config_page():
    app = create_admin_retrieval_app(RetrievalSettingsService(InMemorySettingsStore()))
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/admin/settings/retrieval/ui",
        "headers": [],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)

    assert sent[0]["status"] == 200
    headers = {k.decode().lower(): v.decode() for k, v in sent[0]["headers"]}
    assert headers["content-type"].startswith("text/html")
    html = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    text = html.decode("utf-8")
    assert "bm25_weight" in text
    assert "term_glossary" in text
    assert "rollout_percent" in text
    assert "temperature" in text
    assert "max_tokens" in text


async def test_admin_retrieval_updates_generation_params():
    service = RetrievalSettingsService(InMemorySettingsStore())
    app = create_admin_retrieval_app(service)
    body = json.dumps(
        {
            "updates": {
                "generation.temperature": 0.2,
                "generation.max_tokens": 256,
            }
        }
    ).encode()

    status, payload = await _call(
        app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=body
    )
    assert status == 200
    assert payload["values"]["generation.temperature"] == 0.2
    assert payload["values"]["generation.max_tokens"] == 256

    bad = json.dumps({"updates": {"generation.temperature": 5}}).encode()
    status, _ = await _call(
        app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=bad
    )
    assert status == 400


async def test_admin_retrieval_rejects_non_admin_agent_and_bad_values():
    service = RetrievalSettingsService(InMemorySettingsStore())
    app = create_admin_retrieval_app(service)
    body = json.dumps({"updates": {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}}).encode()

    status, _ = await _call(
        app,
        "PUT",
        "/admin/settings/retrieval",
        headers=_headers(**{"x-roles": "employee"}),
        body=body,
    )
    assert status == 403

    status, payload = await _call(
        app,
        "PUT",
        "/admin/settings/retrieval",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=body,
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"

    bad = json.dumps({"updates": {"retrieval.unknown": 1}}).encode()
    status, _ = await _call(app, "PUT", "/admin/settings/retrieval", headers=_headers(), body=bad)
    assert status == 400
