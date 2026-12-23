"""管理面运营视角看板 API —— FR-15-06。

- GET /admin/operations/dashboard?window_minutes=1440&low_confidence_threshold=0.5&top_n=10
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.operations_dashboard import (
    OperationsDashboardError,
    OperationsDashboardService,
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

DEFAULT_OPERATIONS_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


def create_admin_operations_app(
    service: OperationsDashboardService,
    *,
    readers: frozenset[str] = DEFAULT_OPERATIONS_READERS,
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
        if method != "GET" or path != "/admin/operations/dashboard":
            await _json(send, 404, {"error": "not_found"})
            return
        try:
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            report = await service.report(
                tenant_id,
                window_minutes=_int_param(query, "window_minutes", 1440),
                low_confidence_threshold=_float_param(
                    query, "low_confidence_threshold", 0.5
                ),
                top_n=_int_param(query, "top_n", 10),
            )
        except (OperationsDashboardError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})
            return
        await _json(send, 200, report)

    return app


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }


def _int_param(query: Mapping[str, list[str]], key: str, default: int) -> int:
    values = query.get(key)
    if not values:
        return default
    try:
        return int(values[0])
    except ValueError as exc:
        raise ValueError(f"{key} 必须是整数") from exc


def _float_param(query: Mapping[str, list[str]], key: str, default: float) -> float:
    values = query.get(key)
    if not values:
        return default
    try:
        return float(values[0])
    except ValueError as exc:
        raise ValueError(f"{key} 必须是数字") from exc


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


__all__ = [
    "ASGIApp",
    "DEFAULT_OPERATIONS_READERS",
    "create_admin_operations_app",
]
