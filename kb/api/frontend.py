"""前端静态资源托管与 Web 组合层。

- `create_frontend_app`：从 `dist/` 提供构建后的 SPA（门户 / 管理后台 / 侧边栏入口）。
- `compose_web_app`：把用户面 API、管理面 API 与前端静态资源合并到同一个 ASGI 应用。

既有 `/v1/*`、`/admin/*` API 语义不变；前端 UI 使用 `/portal`、`/console`、
`/embed/sidebar`，避免与管理 API 前缀冲突。
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

_DEFAULT_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".map": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


def _content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _DEFAULT_CONTENT_TYPES:
        return _DEFAULT_CONTENT_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


async def _json(send: Send, status: int, payload: Mapping[str, object]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": body})


async def _redirect(send: Send, location: str) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 302,
            "headers": [(b"location", location.encode("latin-1"))],
        }
    )
    await send({"type": "http.response.body", "body": b""})


def _safe_resolve(dist: Path, relative: str) -> Path | None:
    if "\x00" in relative:
        return None
    candidate = (dist / relative).resolve()
    try:
        candidate.relative_to(dist.resolve())
    except ValueError:
        return None
    return candidate


async def _serve_file(send: Send, path: Path, *, head: bool, immutable: bool = False) -> None:
    try:
        body = await asyncio.to_thread(path.read_bytes)
    except OSError:
        await _json(send, 404, {"error": "not_found"})
        return
    cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", _content_type(path).encode("latin-1")),
                (b"cache-control", cache.encode("latin-1")),
                (b"content-length", str(len(body)).encode("latin-1")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": b"" if head else body})


def _is_spa_route(path: str) -> bool:
    return (
        path == "/"
        or path == "/portal"
        or path.startswith("/portal/")
        or path == "/console"
        or path.startswith("/console/")
    )


def create_frontend_app(dist_dir: str | Path = "web/dist") -> ASGIApp:
    """提供构建产物；非构建目录请求返回 JSON 503/404，不暴露目录遍历。"""
    dist = Path(dist_dir)

    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        if method not in {"GET", "HEAD"}:
            await _json(send, 405, {"error": "method_not_allowed"})
            return
        head = method == "HEAD"
        raw_path = scope.get("path", "/")
        path = unquote(raw_path)

        # 侧边栏独立入口
        if path == "/embed/sidebar" or path.startswith("/embed/sidebar/"):
            index = _safe_resolve(dist, "sidebar.html")
            if index is None or not index.is_file():
                await _json(send, 503, {"error": "frontend_not_built"})
                return
            await _serve_file(send, index, head=head)
            return

        # 静态资源（带哈希的 assets 长期缓存）
        if path.startswith("/assets/") or (
            path not in {"/", "/portal", "/console"} and "." in path.rsplit("/", 1)[-1]
        ):
            relative = path.lstrip("/")
            target = _safe_resolve(dist, relative)
            if target is not None and target.is_file():
                await _serve_file(send, target, head=head, immutable=path.startswith("/assets/"))
                return
            if path.startswith("/assets/"):
                await _json(send, 404, {"error": "not_found"})
                return

        if _is_spa_route(path):
            index = _safe_resolve(dist, "index.html")
            if index is None or not index.is_file():
                await _json(send, 503, {"error": "frontend_not_built"})
                return
            await _serve_file(send, index, head=head)
            return

        await _json(send, 404, {"error": "not_found"})

    return app


def compose_web_app(
    *,
    user_app: ASGIApp,
    admin_app: ASGIApp,
    dist_dir: str | Path = "web/dist",
) -> ASGIApp:
    """组合用户 API、管理 API 与前端静态资源。"""
    frontend = create_frontend_app(dist_dir)

    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        path = scope.get("path", "/")
        if path == "/admin" or path == "/admin/ui":
            await _redirect(send, "/console")
            return
        if path == "/sidebar":
            await _redirect(send, "/embed/sidebar")
            return
        if path == "/v1" or path.startswith("/v1/") or path in {"/health", "/metrics"}:
            await user_app(scope, receive, send)
            return
        if path.startswith("/admin/"):
            await admin_app(scope, receive, send)
            return
        await frontend(scope, receive, send)

    return app


__all__ = ["ASGIApp", "compose_web_app", "create_frontend_app"]
