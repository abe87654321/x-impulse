"""管理面知识源 API —— FR-08-01。

- GET    /admin/sources            列出知识源
- POST   /admin/sources            新增知识源
- GET    /admin/sources/{id}       查看单个知识源
- PUT    /admin/sources/{id}       修改同步策略/范围/受众/状态等
- DELETE /admin/sources/{id}       删除知识源（仍有文档时 409）

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol

from kb.governance.settings_service import (
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)
from kb.ingestion.source_registry import (
    SourceAdminError,
    SourceAlreadyExistsError,
    SourceInUseError,
    SourceNotFoundError,
    SourceRecord,
)

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

DEFAULT_SOURCE_WRITERS = frozenset({ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN})
DEFAULT_SOURCE_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)

_CREATE_FIELDS = frozenset(
    {
        "source_id",
        "source_type",
        "display_name",
        "config",
        "sync_policy",
        "sync_interval_sec",
        "scope_rules",
        "audience",
        "trust_tier",
        "authorization_basis",
        "usage_scope",
    }
)
_UPDATE_FIELDS = frozenset(
    {
        "display_name",
        "config",
        "sync_policy",
        "sync_interval_sec",
        "scope_rules",
        "audience",
        "trust_tier",
        "status",
        "authorization_basis",
        "usage_scope",
    }
)


class SourceRegistryLike(Protocol):
    async def create(self, tenant_id: str, **kwargs: Any) -> SourceRecord: ...

    async def list(self, tenant_id: str) -> list[SourceRecord]: ...

    async def get(self, tenant_id: str, source_id: str) -> SourceRecord | None: ...

    async def update(self, tenant_id: str, source_id: str, **kwargs: Any) -> SourceRecord: ...

    async def delete(self, tenant_id: str, source_id: str) -> None: ...


def create_admin_sources_app(
    registry: SourceRegistryLike,
    *,
    writers: frozenset[str] = DEFAULT_SOURCE_WRITERS,
    readers: frozenset[str] = DEFAULT_SOURCE_READERS,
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
            if path == "/admin/sources" and method == "GET":
                items = await registry.list(tenant_id)
                await _json(send, 200, {"sources": [item.to_dict() for item in items]})
                return
            if path == "/admin/sources" and method == "POST":
                body = await _read_body(receive)
                fields = _fields(body, _CREATE_FIELDS)
                if not {"source_id", "source_type", "display_name"} <= set(fields):
                    await _json(send, 400, {"error": "invalid_source"})
                    return
                created = await registry.create(tenant_id, **fields)
                await _json(send, 201, {"source": created.to_dict()})
                return
            if path.startswith("/admin/sources/"):
                source_id = path[len("/admin/sources/") :]
                if not source_id or "/" in source_id:
                    await _json(send, 404, {"error": "not_found"})
                    return
                if method == "GET":
                    record = await registry.get(tenant_id, source_id)
                    if record is None:
                        await _json(send, 404, {"error": "source_not_found"})
                        return
                    await _json(send, 200, {"source": record.to_dict()})
                    return
                if method == "PUT":
                    body = await _read_body(receive)
                    fields = _fields(body, _UPDATE_FIELDS)
                    record = await registry.update(tenant_id, source_id, **fields)
                    await _json(send, 200, {"source": record.to_dict()})
                    return
                if method == "DELETE":
                    await registry.delete(tenant_id, source_id)
                    await _json(send, 200, {"deleted": source_id})
                    return
            await _json(send, 404, {"error": "not_found"})
        except SourceNotFoundError:
            await _json(send, 404, {"error": "source_not_found"})
        except (SourceAlreadyExistsError, SourceInUseError) as exc:
            await _json(send, 409, {"error": "conflict", "message": str(exc)})
        except (SourceAdminError, ValueError):
            await _json(send, 400, {"error": "invalid_source"})

    return app


def _fields(body: Mapping[str, Any], allowed: frozenset[str]) -> dict[str, object]:
    if not isinstance(body, dict):
        raise SourceAdminError("body must be object")
    unknown = set(body) - allowed
    if unknown:
        raise SourceAdminError(f"未知字段：{sorted(unknown)}")
    return dict(body)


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
    "DEFAULT_SOURCE_READERS",
    "DEFAULT_SOURCE_WRITERS",
    "create_admin_sources_app",
]
