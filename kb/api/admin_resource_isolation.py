"""管理面索引侧资源隔离策略 API —— FR-16-05。"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from kb.governance.resource_isolation import (
    ResourceIsolationError,
    ResourceIsolationService,
)
from kb.governance.settings_service import SettingsWriteDenied

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

PATH = "/admin/settings/resource-isolation"


def create_admin_resource_isolation_app(service: ResourceIsolationService) -> ASGIApp:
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
        roles = [r.strip() for r in headers.get("x-roles", "").split(",") if r.strip()]
        tenant_id = headers.get("x-tenant-id", "")
        if not tenant_id:
            await _json(send, 400, {"error": "missing_tenant"})
            return
        if method == "PUT" and headers.get("x-actor-type", "human").lower() == "agent":
            await _json(
                send,
                403,
                {
                    "error": "agent_execution_forbidden",
                    "message": "Agent 只能提交提案，不能直接执行管理动作",
                },
            )
            return
        try:
            if path == PATH and method == "GET":
                if not any(role in service._readers for role in roles):  # noqa: SLF001
                    await _json(send, 403, {"error": "forbidden"})
                    return
                policy = await service.policy_for(tenant_id)
                await _json(send, 200, {"policy": policy.to_dict()})
                return
            if path == PATH and method == "PUT":
                body = await _read_body(receive)
                policy = await service.update_policy(
                    roles, tenant_id, body, updated_by=principal
                )
                await _json(send, 200, {"policy": policy.to_dict()})
                return
            await _json(send, 404, {"error": "not_found"})
        except SettingsWriteDenied:
            await _json(send, 403, {"error": "forbidden"})
        except (ResourceIsolationError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})

    return app


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }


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


__all__ = ["ASGIApp", "PATH", "create_admin_resource_isolation_app"]
