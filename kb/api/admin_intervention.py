"""管理面人工干预 API —— FR-14-07。

- POST /admin/intervention/answers/{id}/takedown   答案下架
- GET  /admin/intervention/answers/takedowns       下架记录列表
- GET  /admin/intervention/qa-kill-switches        紧急停用问答开关
- PUT  /admin/intervention/qa-kill-switches        新增/更新停用关键词

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.human_intervention import (
    DEFAULT_INTERVENTION_READERS,
    HumanInterventionService,
    InterventionError,
    InterventionNotFound,
)
from kb.governance.settings_service import SettingsWriteDenied

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

_TAKEDOWN_PREFIX = "/admin/intervention/answers/"
_TAKEDOWN_SUFFIX = "/takedown"
_LIST_TAKEDOWNS = "/admin/intervention/answers/takedowns"
_KILL_SWITCHES = "/admin/intervention/qa-kill-switches"


def create_admin_intervention_app(service: HumanInterventionService) -> ASGIApp:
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
        elif not any(role in DEFAULT_INTERVENTION_READERS for role in roles):
            await _json(send, 403, {"error": "forbidden"})
            return
        try:
            if method == "GET" and path == _LIST_TAKEDOWNS:
                limit = _int_param(_query(scope), "limit", 100)
                records = await service.list_takedowns(tenant_id, limit=limit)
                await _json(send, 200, {"takedowns": [r.to_dict() for r in records]})
                return
            if method == "GET" and path == _KILL_SWITCHES:
                switches = await service.kill_switches_for(tenant_id)
                await _json(send, 200, {"kill_switches": [s.to_dict() for s in switches]})
                return
            if method == "PUT" and path == _KILL_SWITCHES:
                body = await _read_body(receive)
                if set(body) != {"keyword", "enabled", "reason"}:
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                switches = await service.set_kill_switch(
                    tenant_id,
                    body["keyword"],  # type: ignore[arg-type]
                    enabled=body["enabled"],  # type: ignore[arg-type]
                    reason=body["reason"],  # type: ignore[arg-type]
                    actor_id=principal,
                    roles=roles,
                )
                await _json(
                    send, 200, {"kill_switches": [s.to_dict() for s in switches]}
                )
                return
            if (
                method == "POST"
                and path.startswith(_TAKEDOWN_PREFIX)
                and path.endswith(_TAKEDOWN_SUFFIX)
            ):
                answer_id = path[len(_TAKEDOWN_PREFIX) : -len(_TAKEDOWN_SUFFIX)]
                body = await _read_body(receive)
                reason = body.get("reason")
                if not isinstance(reason, str):
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                record = await service.takedown_answer(
                    tenant_id, answer_id, reason, actor_id=principal, roles=roles
                )
                await _json(send, 200, {"takedown": record.to_dict()})
                return
            await _json(send, 404, {"error": "not_found"})
        except InterventionNotFound:
            await _json(send, 404, {"error": "not_found"})
        except SettingsWriteDenied:
            await _json(send, 403, {"error": "forbidden"})
        except (InterventionError, ValueError):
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


__all__ = ["ASGIApp", "create_admin_intervention_app"]
