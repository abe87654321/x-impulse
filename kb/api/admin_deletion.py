"""管理面删除链路可观测 API —— FR-15-04。

- GET /admin/deletion/observability?window_minutes=1440

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.deletion_observability import (
    DeletionObservabilityError,
    DeletionObservabilityService,
)
from kb.governance.settings_service import (
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

DEFAULT_DELETION_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


def create_admin_deletion_app(
    service: DeletionObservabilityService,
    *,
    readers: frozenset[str] = DEFAULT_DELETION_READERS,
) -> ASGIApp:
    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        headers = _headers(scope)
        if not headers.get("x-principal-id"):
            await _json(send, 401, {"error": "missing_principal"})
            return
        roles = [role.strip() for role in headers.get("x-roles", "").split(",") if role.strip()]
        tenant_id = headers.get("x-tenant-id", "")
        if not tenant_id:
            await _json(send, 400, {"error": "missing_tenant"})
            return
        if not any(role in readers for role in roles):
            await _json(send, 403, {"error": "forbidden"})
            return
        if method != "GET" or path != "/admin/deletion/observability":
            await _json(send, 404, {"error": "not_found"})
            return
        try:
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            raw_window = query.get("window_minutes", ["1440"])[0]
            window_minutes = int(raw_window)
            report = await service.report(tenant_id, window_minutes=window_minutes)
        except (DeletionObservabilityError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})
            return
        await _json(send, 200, report)

    return app


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }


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


__all__ = ["ASGIApp", "DEFAULT_DELETION_READERS", "create_admin_deletion_app"]
