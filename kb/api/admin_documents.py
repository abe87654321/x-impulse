"""管理面文档 API —— FR-08-02 / FR-08-03。

- GET  /admin/documents                  浏览文档（source_id / status / limit / offset）
- POST /admin/documents/upload           手动上传 txt/md 文档入库（FR-01-07）
- GET  /admin/documents/{doc_id}         查看文档与 chunk 解析结果
- POST /admin/documents/{doc_id}/takedown 一键屏蔽单篇文档
- POST /admin/sources/{source_id}/takedown 一键屏蔽整个知识源下的文档

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol
from urllib.parse import parse_qs

from kb.governance.settings_service import (
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)
from kb.indexing.document_admin import (
    DocumentDetail,
    DocumentNotFoundError,
    DocumentRerunResult,
    DocumentSummary,
    RerunFailedError,
    RerunUnavailableError,
)
from kb.indexing.document_rerun import SourceDocumentNotFoundError
from kb.indexing.document_upload import DocumentUploadError, UploadResult

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

DEFAULT_DOCUMENT_WRITERS = frozenset({ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN})
DEFAULT_DOCUMENT_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


class DocumentAdminLike(Protocol):
    async def list_documents(
        self,
        tenant_id: str,
        *,
        source_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DocumentSummary]: ...

    async def get_document(self, tenant_id: str, doc_id: str) -> DocumentDetail | None: ...

    async def takedown_document(self, tenant_id: str, doc_id: str) -> DocumentSummary: ...

    async def takedown_source(self, tenant_id: str, source_id: str) -> list[DocumentSummary]: ...

    async def rerun_document(self, tenant_id: str, doc_id: str) -> DocumentRerunResult: ...


class DocumentUploadLike(Protocol):
    async def upload_document(
        self,
        tenant_id: str,
        source_id: str,
        filename: str,
        content: str,
        *,
        mime_type: str | None = None,
    ) -> UploadResult: ...


def create_admin_documents_app(
    admin: DocumentAdminLike,
    *,
    upload: DocumentUploadLike | None = None,
    writers: frozenset[str] = DEFAULT_DOCUMENT_WRITERS,
    readers: frozenset[str] = DEFAULT_DOCUMENT_READERS,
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
            if method == "GET" and path == "/admin/documents":
                query = _query(scope)
                source_id = _first(query, "source_id")
                status = _first(query, "status")
                limit = _int_param(query, "limit", 100)
                offset = _int_param(query, "offset", 0)
                docs = await admin.list_documents(
                    tenant_id,
                    source_id=source_id,
                    status=status,
                    limit=limit,
                    offset=offset,
                )
                await _json(send, 200, {"documents": [doc.to_dict() for doc in docs]})
                return
            if method == "POST" and path == "/admin/documents/upload":
                if upload is None:
                    await _json(send, 503, {"error": "upload_unavailable"})
                    return
                body = await _read_body(receive)
                source_id = str(body.get("source_id") or "").strip()
                filename = str(body.get("filename") or "").strip()
                content = body.get("content")
                raw_mime = body.get("mime_type")
                if not source_id or not filename or not isinstance(content, str):
                    await _json(
                        send,
                        400,
                        {
                            "error": "invalid_request",
                            "message": "source_id / filename / content 必填",
                        },
                    )
                    return
                try:
                    upload_result = await upload.upload_document(
                        tenant_id,
                        source_id,
                        filename,
                        content,
                        mime_type=raw_mime if isinstance(raw_mime, str) else None,
                    )
                except DocumentUploadError as exc:
                    await _json(send, 400, {"error": "upload_failed", "message": str(exc)})
                    return
                await _json(send, 200, {"upload": upload_result.to_dict()})
                return
            if (
                method == "POST"
                and path.startswith("/admin/documents/")
                and path.endswith("/rerun")
            ):
                doc_id = path[len("/admin/documents/") : -len("/rerun")]
                result = await admin.rerun_document(tenant_id, doc_id)
                await _json(send, 200, result.to_dict())
                return
            if (
                method == "POST"
                and path.startswith("/admin/documents/")
                and path.endswith("/takedown")
            ):
                doc_id = path[len("/admin/documents/") : -len("/takedown")]
                summary = await admin.takedown_document(tenant_id, doc_id)
                await _json(send, 200, {"document": summary.to_dict()})
                return
            if method == "GET" and path.startswith("/admin/documents/"):
                doc_id = path[len("/admin/documents/") :]
                detail = await admin.get_document(tenant_id, doc_id)
                if detail is None:
                    await _json(send, 404, {"error": "document_not_found"})
                    return
                await _json(send, 200, {"document": detail.to_dict()})
                return
            if (
                method == "POST"
                and path.startswith("/admin/sources/")
                and path.endswith("/takedown")
            ):
                source_id = path[len("/admin/sources/") : -len("/takedown")]
                taken = await admin.takedown_source(tenant_id, source_id)
                await _json(send, 200, {"documents": [doc.to_dict() for doc in taken]})
                return
            await _json(send, 404, {"error": "not_found"})
        except (DocumentNotFoundError, SourceDocumentNotFoundError):
            await _json(send, 404, {"error": "document_not_found"})
        except RerunUnavailableError:
            await _json(send, 503, {"error": "rerun_unavailable"})
        except RerunFailedError as exc:
            await _json(send, 502, {"error": "rerun_failed", "message": str(exc)})
        except ValueError:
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
    "DEFAULT_DOCUMENT_READERS",
    "DEFAULT_DOCUMENT_WRITERS",
    "create_admin_documents_app",
]
