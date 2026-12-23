"""管理面冲突检测报告 API —— FR-08-09。

- GET /admin/conflicts?min_similarity=0.6&limit=20

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.conflict_detection import (
    ConflictDetectionError,
    ConflictDetectionService,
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

DEFAULT_CONFLICT_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


def create_admin_conflicts_app(
    service: ConflictDetectionService,
    *,
    readers: frozenset[str] = DEFAULT_CONFLICT_READERS,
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
        if method != "GET" or path != "/admin/conflicts":
            await _json(send, 404, {"error": "not_found"})
            return
        try:
            query = _query(scope)
            report = await service.report(
                tenant_id,
                min_similarity=_float_param(query, "min_similarity", 0.6),
                limit=_int_param(query, "limit", 20),
            )
        except (ConflictDetectionError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})
            return
        await _json(send, 200, report.to_dict())

    return app


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }


def _query(scope: Mapping[str, Any]) -> dict[str, list[str]]:
    raw = scope.get("query_string", b"")
    if isinstance(raw, str):
        raw = raw.encode("latin-1")
    return parse_qs(raw.decode("latin-1"))


def _first(query: Mapping[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    return values[0] if values else None


def _float_param(query: Mapping[str, list[str]], key: str, default: float) -> float:
    raw = _first(query, key)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{key} 必须是数字") from exc


def _int_param(query: Mapping[str, list[str]], key: str, default: int) -> int:
    raw = _first(query, key)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{key} 必须是整数") from exc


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


__all__ = ["ASGIApp", "DEFAULT_CONFLICT_READERS", "create_admin_conflicts_app"]
