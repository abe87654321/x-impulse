"""管理面答案可解释回放 API —— FR-14-09。

- GET /admin/answers/{answer_id}/explain  回放问题→答案→引用证据→审计事件

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from kb.governance.answer_explain import AnswerExplainService, AnswerNotFoundError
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

DEFAULT_EXPLAIN_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
        ROLE_EXPERT,
    }
)
_PREFIX = "/admin/answers/"
_SUFFIX = "/explain"


def create_admin_explain_app(
    service: AnswerExplainService,
    *,
    readers: frozenset[str] = DEFAULT_EXPLAIN_READERS,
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
        if (
            method != "GET"
            or not path.startswith(_PREFIX)
            or not path.endswith(_SUFFIX)
        ):
            await _json(send, 404, {"error": "not_found"})
            return
        answer_id = path[len(_PREFIX) : -len(_SUFFIX)]
        if not answer_id or "/" in answer_id:
            await _json(send, 404, {"error": "not_found"})
            return
        try:
            explanation = await service.explain(tenant_id, answer_id)
        except AnswerNotFoundError:
            await _json(send, 404, {"error": "answer_not_found"})
            return
        await _json(send, 200, {"explanation": explanation.to_dict()})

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


__all__ = [
    "ASGIApp",
    "DEFAULT_EXPLAIN_READERS",
    "create_admin_explain_app",
]
