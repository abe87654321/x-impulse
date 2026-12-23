"""统一管理面 ASGI 入口：按路径分发到各子应用。"""

from __future__ import annotations

import json

from kb.api.admin_app import compose_admin_apps, create_admin_app
from kb.governance.content_safety import ContentSafetyService
from kb.governance.privacy_settings import PrivacySettingsService
from kb.governance.retrieval_settings import RetrievalSettingsService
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


def _marker(name: str):
    async def app(scope, receive, send):
        del receive
        body = json.dumps({"app": name, "path": scope["path"]}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})

    return app


async def test_compose_admin_apps_routes_by_path_with_takedown_precedence():
    app = compose_admin_apps(
        {
            "sources": _marker("sources"),
            "documents": _marker("documents"),
            "retrieval": _marker("retrieval"),
            "content_safety": _marker("content_safety"),
            "privacy": _marker("privacy"),
            "feedback": _marker("feedback"),
            "curated_qa": _marker("curated_qa"),
            "usage": _marker("usage"),
            "monitor": _marker("monitor"),
            "gaps": _marker("gaps"),
            "conflicts": _marker("conflicts"),
            "evaluation": _marker("evaluation"),
            "observability": _marker("observability"),
            "compliance": _marker("compliance"),
            "explain": _marker("explain"),
            "intervention": _marker("intervention"),
            "filing": _marker("filing"),
            "traces": _marker("traces"),
            "deletion": _marker("deletion"),
            "operations": _marker("operations"),
            "slo": _marker("slo"),
            "vector_health": _marker("vector_health"),
            "review": _marker("review"),
        }
    )
    cases = [
        ("/admin/sources", "sources"),
        ("/admin/sources/src_1", "sources"),
        ("/admin/sources/src_1/takedown", "documents"),
        ("/admin/documents/doc_1/rerun", "documents"),
        ("/admin/settings/retrieval/ui", "retrieval"),
        ("/admin/settings/content-safety", "content_safety"),
        ("/admin/settings/privacy", "privacy"),
        ("/admin/feedback/fb_1/resolve", "feedback"),
        ("/admin/curated-qa/qa_1/review", "curated_qa"),
        ("/admin/usage/ui", "usage"),
        ("/admin/monitor", "monitor"),
        ("/admin/knowledge-gaps", "gaps"),
        ("/admin/conflicts", "conflicts"),
        ("/admin/eval/sets", "evaluation"),
        ("/admin/observability/alerts", "observability"),
        ("/admin/compliance/settings", "compliance"),
        ("/admin/answers/ans_1/explain", "explain"),
        ("/admin/intervention/qa-kill-switches", "intervention"),
        ("/admin/compliance/filing", "filing"),
        ("/admin/traces/trc_1", "traces"),
        ("/admin/deletion/observability", "deletion"),
        ("/admin/operations/dashboard", "operations"),
        ("/admin/observability/slo", "slo"),
        ("/admin/observability/vector-health", "vector_health"),
        ("/admin/review/config", "review"),
    ]
    for path, expected in cases:
        status, payload = await _call(app, "GET", path)
        assert status == 200
        assert payload["app"] == expected, path

    status, payload = await _call(app, "GET", "/admin/unknown")
    assert status == 404
    assert payload["error"] == "not_found"


async def test_compose_admin_apps_skips_unconfigured_routes():
    app = compose_admin_apps({"sources": _marker("sources")})
    status, payload = await _call(app, "GET", "/admin/feedback")
    assert status == 404
    assert payload["error"] == "not_found"

    status, payload = await _call(app, "GET", "/health")
    assert status == 404


async def test_create_admin_app_wires_services_into_one_app():
    store = InMemorySettingsStore()
    app = create_admin_app(
        retrieval=RetrievalSettingsService(store),
        privacy=PrivacySettingsService(store),
        content_safety=ContentSafetyService(store),
    )
    headers = {
        "x-principal-id": "admin",
        "x-roles": "system_admin",
        "x-tenant-id": "t1",
    }
    status, payload = await _call(
        app, "GET", "/admin/settings/retrieval", headers=headers
    )
    assert status == 200
    assert payload["values"] == {}

    status, payload = await _call(
        app, "GET", "/admin/settings/privacy", headers=headers
    )
    assert status == 200
    assert payload["retain_raw_questions"] is False

    status, payload = await _call(
        app, "GET", "/admin/settings/content-safety", headers=headers
    )
    assert status == 200
    assert payload["rules"] == []

    status, _ = await _call(app, "GET", "/admin/sources", headers=headers)
    assert status == 404


async def _call_raw(app, method, path):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": b"",
        "headers": [],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    headers = {k.decode().lower(): v.decode() for k, v in sent[0]["headers"]}
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, headers, body.decode("utf-8")


async def test_admin_nav_page_lists_console_entries():
    app = create_admin_app(retrieval=RetrievalSettingsService(InMemorySettingsStore()))
    for path in ("/admin", "/admin/ui"):
        status, headers, html = await _call_raw(app, "GET", path)
        assert status == 200
        assert headers["content-type"].startswith("text/html")
        for link in (
            "/admin/settings/retrieval/ui",
            "/admin/usage/ui",
            "/v1/retrieval/diagnostics/ui",
            "/admin/sources",
            "/admin/feedback",
            "/admin/curated-qa",
            "/admin/monitor",
            "/admin/knowledge-gaps",
            "/admin/conflicts",
        ):
            assert link in html
        assert "管理后台" in html
