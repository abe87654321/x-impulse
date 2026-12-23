"""管理面精选问答 API —— FR-08-06。

- GET  /admin/curated-qa              列表（可按 review_state / active_only 过滤）
- POST /admin/curated-qa              新建（初始 needs_review，待审核）
- GET  /admin/curated-qa/{id}         单条查看
- PUT  /admin/curated-qa/{id}         修改内容（内容变更会退回 needs_review）
- POST /admin/curated-qa/{id}/review  审核：active / needs_review / retired

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.curated_qa import (
    CuratedQaError,
    CuratedQaNotFoundError,
    CuratedQaService,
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

DEFAULT_QA_WRITERS = frozenset({ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN})
DEFAULT_QA_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)
_BASE = "/admin/curated-qa"


def create_admin_curated_qa_app(
    service: CuratedQaService,
    *,
    writers: frozenset[str] = DEFAULT_QA_WRITERS,
    readers: frozenset[str] = DEFAULT_QA_READERS,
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
            if path == _BASE and method == "GET":
                query = _query(scope)
                review_state = _first(query, "review_state")
                active_only = _bool_param(query, "active_only", False)
                limit = _int_param(query, "limit", 100)
                offset = _int_param(query, "offset", 0)
                records = await service.list(
                    tenant_id,
                    review_state=review_state,
                    active_only=active_only,
                    limit=limit,
                    offset=offset,
                )
                await _json(send, 200, {"items": [item.to_dict() for item in records]})
                return
            if path == _BASE and method == "POST":
                body = await _read_body(receive)
                citations = body.get("citations", [])
                if not isinstance(citations, (list, tuple)):
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                owner_id = body.get("owner_id", principal)
                if not isinstance(owner_id, str):
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                question_pattern = body.get("question_pattern")
                answer_text = body.get("answer_text")
                if not isinstance(question_pattern, str) or not isinstance(answer_text, str):
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                record = await service.create(
                    tenant_id,
                    question_pattern=question_pattern,
                    answer_text=answer_text,
                    owner_id=owner_id,
                    citations=citations,
                    effective_until=body.get("effective_until"),
                    actor_id=principal,
                )
                await _json(send, 201, {"qa": record.to_dict()})
                return
            if path.startswith(_BASE + "/"):
                rest = path[len(_BASE) + 1 :]
                if method == "POST" and rest.endswith("/review"):
                    qa_id = rest[: -len("/review")]
                    body = await _read_body(receive)
                    review_state = body.get("review_state")
                    if not isinstance(review_state, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    record = await service.review(
                        tenant_id, qa_id, review_state, actor_id=principal
                    )
                    await _json(send, 200, {"qa": record.to_dict()})
                    return
                if method == "GET":
                    record = await service.get(tenant_id, rest)
                    await _json(send, 200, {"qa": record.to_dict()})
                    return
                if method == "PUT":
                    body = await _read_body(receive)
                    record = await service.update(
                        tenant_id, rest, body, actor_id=principal
                    )
                    await _json(send, 200, {"qa": record.to_dict()})
                    return
            await _json(send, 404, {"error": "not_found"})
        except CuratedQaNotFoundError:
            await _json(send, 404, {"error": "curated_qa_not_found"})
        except (CuratedQaError, ValueError):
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


def _bool_param(query: Mapping[str, list[str]], key: str, default: bool) -> bool:
    raw = _first(query, key)
    if raw is None:
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes"}:
        return True
    if lowered in {"0", "false", "no"}:
        return False
    raise ValueError(f"{key} 必须是布尔值")


def _int_param(query: Mapping[str, list[str]], key: str, default: int) -> int:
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
    "DEFAULT_QA_READERS",
    "DEFAULT_QA_WRITERS",
    "create_admin_curated_qa_app",
]
