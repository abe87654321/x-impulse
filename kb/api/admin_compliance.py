"""管理面生成式 AI 合规 API —— FR-14。

- GET /admin/compliance/settings          禁答话题 + AIGC 标识配置
- PUT /admin/compliance/forbidden-topics  更新禁答话题
- PUT /admin/compliance/aigc-label        更新 AIGC 标识

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from kb.governance.ai_compliance import AiComplianceError, AiComplianceService
from kb.governance.settings_service import SettingsWriteDenied

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

SETTINGS_PATH = "/admin/compliance/settings"
TOPICS_PATH = "/admin/compliance/forbidden-topics"
LABEL_PATH = "/admin/compliance/aigc-label"


def create_admin_compliance_app(service: AiComplianceService) -> ASGIApp:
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
        if method != "GET":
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
        try:
            if method == "GET" and path == SETTINGS_PATH:
                await _json(send, 200, await service.snapshot_for(roles, tenant_id))
                return
            if method == "PUT" and path == TOPICS_PATH:
                body = await _read_body(receive)
                if set(body) != {"topics"}:
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                topics = await service.update_topics(
                    roles, tenant_id, body["topics"], updated_by=principal
                )
                await _json(send, 200, {"topics": list(topics)})
                return
            if method == "PUT" and path == LABEL_PATH:
                body = await _read_body(receive)
                if set(body) != {"enabled", "text"}:
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                label = await service.update_aigc_label(
                    roles,
                    tenant_id,
                    enabled=body["enabled"],
                    text=body["text"],
                    updated_by=principal,
                )
                await _json(send, 200, {"aigc_label": label.to_dict()})
                return
            await _json(send, 404, {"error": "not_found"})
        except SettingsWriteDenied:
            await _json(send, 403, {"error": "forbidden"})
        except (AiComplianceError, ValueError):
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


__all__ = [
    "ASGIApp",
    "LABEL_PATH",
    "SETTINGS_PATH",
    "TOPICS_PATH",
    "create_admin_compliance_app",
]
