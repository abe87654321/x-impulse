"""管理面可观测性 API —— FR-15。

- GET /admin/observability/alerts         当前告警与阈值
- PUT /admin/observability/alerts/rules   更新告警阈值（免改代码）

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.observability import ObservabilityError, ObservabilityService
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    SettingsWriteDenied,
)

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

ALERTS_PATH = "/admin/observability/alerts"
RULES_PATH = "/admin/observability/alerts/rules"


def create_admin_observability_app(
    service: ObservabilityService,
    *,
    readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
) -> ASGIApp:
    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        headers = _headers(scope)
        principal = headers.get("x-principal-id")
        if not principal:
            await _json(send, 401, {"error": "missing_principal"})
            return
        roles = [role.strip() for role in headers.get("x-roles", "").split(",") if role.strip()]
        tenant_id = headers.get("x-tenant-id", "")
        if not tenant_id:
            await _json(send, 400, {"error": "missing_tenant"})
            return
        is_get = method == "GET" and path == ALERTS_PATH
        is_put = method == "PUT" and path == RULES_PATH
        if is_put:
            if headers.get("x-actor-type", "human").lower() == "agent":
                await _json(
                    send,
                    403,
                    {
                        "error": "agent_execution_forbidden",
                        "message": "Agent 只能提交提案，不能直接执行管理动作",
                    },
                )
                return
        elif is_get:
            if not any(role in readers for role in roles):
                await _json(send, 403, {"error": "forbidden"})
                return
        else:
            await _json(send, 404, {"error": "not_found"})
            return
        try:
            if is_get:
                window = _int_param(_query(scope), "window_minutes", 60)
                alerts = await service.alerts(tenant_id, window_minutes=window)
                rules = await service.rules_for(tenant_id)
                await _json(
                    send,
                    200,
                    {"alerts": list(alerts), "rules": rules.to_dict()},
                )
                return
            body = await _read_body(receive)
            rules = await service.update_rules(
                roles, tenant_id, body, updated_by=principal
            )
            await _json(send, 200, {"rules": rules.to_dict()})
        except SettingsWriteDenied:
            await _json(send, 403, {"error": "forbidden"})
        except (ObservabilityError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})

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


def _int_param(query: Mapping[str, list[str]], key: str, default: int) -> int:
    values = query.get(key)
    if not values:
        return default
    try:
        return int(values[0])
    except ValueError as exc:
        raise ValueError(f"{key} 必须是整数") from exc


async def _read_body(receive: Receive) -> dict[str, Any]:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] == "http.request":
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
    payload = json.loads(b"".join(chunks) or b"{}")
    if not isinstance(payload, dict):
        raise ValueError("body must be object")
    return payload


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
    "ALERTS_PATH",
    "ASGIApp",
    "RULES_PATH",
    "create_admin_observability_app",
]
