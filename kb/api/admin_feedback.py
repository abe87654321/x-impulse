"""管理面反馈处理 API —— FR-08-07。

- GET  /admin/feedback                 查看反馈（可按 status / rating 过滤）
- GET  /admin/feedback/{id}            查看单条反馈
- POST /admin/feedback/{id}/assign     分配给专家处理
- POST /admin/feedback/{id}/resolve    标记已解决（需填写处理说明）
- POST /admin/feedback/{id}/wontfix    标记不处理

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, cast
from urllib.parse import parse_qs

from kb.governance.feedback import (
    FeedbackError,
    FeedbackNotFoundError,
    FeedbackService,
    InvalidFeedbackTransition,
)
from kb.governance.settings_service import (
    ROLE_EXPERT,
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

DEFAULT_FEEDBACK_WRITERS = frozenset(
    {ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN, ROLE_EXPERT}
)
DEFAULT_FEEDBACK_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_EXPERT,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


def create_admin_feedback_app(
    service: FeedbackService,
    *,
    writers: frozenset[str] = DEFAULT_FEEDBACK_WRITERS,
    readers: frozenset[str] = DEFAULT_FEEDBACK_READERS,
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
            if not any(role in writers for role in roles):
                await _json(send, 403, {"error": "forbidden"})
                return
        elif not any(role in readers for role in roles):
            await _json(send, 403, {"error": "forbidden"})
            return

        try:
            if method == "GET" and path == "/admin/feedback":
                query = _query(scope)
                status = _first(query, "status")
                rating = _int_param(query, "rating", None)
                limit = cast(int, _int_param(query, "limit", 100))
                offset = cast(int, _int_param(query, "offset", 0))
                records = await service.list(
                    tenant_id, status=status, rating=rating, limit=limit, offset=offset
                )
                await _json(send, 200, {"feedback": [item.to_dict() for item in records]})
                return
            if method == "GET" and path.startswith("/admin/feedback/"):
                feedback_id = path[len("/admin/feedback/") :]
                record = await service.get(tenant_id, feedback_id)
                await _json(send, 200, {"feedback": record.to_dict()})
                return
            if method == "POST" and path.startswith("/admin/feedback/"):
                rest = path[len("/admin/feedback/") :]
                feedback_id, _, action = rest.partition("/")
                body = await _read_body(receive)
                if action == "assign":
                    expert_id = body.get("expert_id")
                    if not isinstance(expert_id, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    record = await service.assign(
                        tenant_id, feedback_id, expert_id, actor_id=principal
                    )
                elif action == "resolve":
                    note = body.get("resolution_note", body.get("note"))
                    if not isinstance(note, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    record = await service.resolve(
                        tenant_id, feedback_id, note, actor_id=principal
                    )
                elif action == "wontfix":
                    note = body.get("resolution_note", body.get("note"))
                    if note is not None and not isinstance(note, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    record = await service.wontfix(
                        tenant_id, feedback_id, note, actor_id=principal
                    )
                else:
                    await _json(send, 404, {"error": "not_found"})
                    return
                await _json(send, 200, {"feedback": record.to_dict()})
                return
            await _json(send, 404, {"error": "not_found"})
        except FeedbackNotFoundError:
            await _json(send, 404, {"error": "feedback_not_found"})
        except InvalidFeedbackTransition as exc:
            await _json(send, 409, {"error": "invalid_transition", "message": str(exc)})
        except (FeedbackError, ValueError):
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


def _first(query: Mapping[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    return values[0] if values else None


def _int_param(query: Mapping[str, list[str]], key: str, default: int | None) -> int | None:
    raw = _first(query, key)
    if raw is None:
        return default
    try:
        return int(raw)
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
    "ASGIApp",
    "DEFAULT_FEEDBACK_READERS",
    "DEFAULT_FEEDBACK_WRITERS",
    "create_admin_feedback_app",
]
