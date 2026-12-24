"""前端静态托管、Web 组合层与身份引导接口。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from kb.api.app import create_app
from kb.api.frontend import compose_web_app, create_frontend_app


async def _call(
    app: Any,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    sent: list[dict[str, Any]] = []
    raw_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": b"",
        "headers": raw_headers,
    }
    await app(scope, receive, send)
    status = int(sent[0]["status"])
    response_headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in sent[0].get("headers", [])
    }
    body = b"".join(
        message.get("body", b"") for message in sent if message["type"] == "http.response.body"
    )
    return status, response_headers, body


async def test_me_requires_identity_headers_and_returns_identity():
    app = create_app(object())  # type: ignore[arg-type]

    status, _, body = await _call(app, "GET", "/v1/me")
    assert status == 401
    assert json.loads(body)["error"] == "missing_principal"

    status, _, body = await _call(
        app,
        "GET",
        "/v1/me",
        headers={"x-principal-id": "alice"},
    )
    assert status == 400
    assert json.loads(body)["error"] == "missing_tenant"

    status, _, body = await _call(
        app,
        "GET",
        "/v1/me",
        headers={
            "x-principal-id": "alice",
            "x-tenant-id": "default",
            "x-roles": "knowledge_admin, system_admin",
            "x-channel": "web",
        },
    )
    assert status == 200
    assert json.loads(body) == {
        "principal_id": "alice",
        "tenant_id": "default",
        "roles": ["knowledge_admin", "system_admin"],
        "channel": "web",
    }


def _make_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>portal-console</html>", encoding="utf-8")
    (dist / "sidebar.html").write_text("<html>sidebar</html>", encoding="utf-8")
    (dist / "assets" / "app-abc.js").write_text("console.log(1)", encoding="utf-8")
    return dist


async def test_frontend_serves_spa_fallback_assets_and_rejects_traversal(tmp_path):
    dist = _make_dist(tmp_path)
    app = create_frontend_app(dist)

    status, _, body = await _call(app, "GET", "/console/sources")
    assert status == 200
    assert b"portal-console" in body

    status, _, body = await _call(app, "GET", "/portal/history")
    assert status == 200
    assert b"portal-console" in body

    status, _, body = await _call(app, "GET", "/embed/sidebar")
    assert status == 200
    assert b"sidebar" in body

    status, headers, body = await _call(app, "GET", "/assets/app-abc.js")
    assert status == 200
    assert headers["cache-control"] == "public, max-age=31536000, immutable"
    assert body == b"console.log(1)"

    status, _, _ = await _call(app, "GET", "/assets/..%2f..%2fsecret.txt")
    assert status == 404

    status, _, _ = await _call(app, "POST", "/console")
    assert status == 405


async def test_frontend_returns_503_when_dist_not_built(tmp_path):
    app = create_frontend_app(tmp_path / "missing")

    status, _, body = await _call(app, "GET", "/console")
    assert status == 503
    assert json.loads(body)["error"] == "frontend_not_built"


async def test_compose_web_app_routes_api_admin_and_frontend(tmp_path):
    dist = _make_dist(tmp_path)
    calls: list[str] = []

    async def user_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        calls.append("user:" + scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"user"})

    async def admin_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        calls.append("admin:" + scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"admin"})

    app = compose_web_app(user_app=user_app, admin_app=admin_app, dist_dir=dist)

    status, headers, _ = await _call(app, "GET", "/admin")
    assert status == 302
    assert headers["location"] == "/console"

    status, headers, _ = await _call(app, "GET", "/sidebar")
    assert status == 302
    assert headers["location"] == "/embed/sidebar"

    status, _, body = await _call(app, "GET", "/v1/me")
    assert status == 200 and body == b"user"

    status, _, body = await _call(app, "GET", "/admin/sources")
    assert status == 200 and body == b"admin"

    status, _, body = await _call(app, "GET", "/console/sources")
    assert status == 200 and b"portal-console" in body

    assert calls == ["user:/v1/me", "admin:/admin/sources"]
