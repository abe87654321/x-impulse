"""最小 ASGI HTTP 层 —— /health、/v1/ask 与 /v1/ask/stream。

身份：只接受显式 `x-principal-id`。缺失即 401，不做匿名降级（I-10）。
真实部署必须在网关完成 IdP/令牌校验；本层不自行解析或放宽认证。

限流触发时返回 429 + `Retry-After`，不静默丢弃（FR-16-03）。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

from kb.api.answer_access import (
    AnswerAccessService,
    AnswerNotFound,
    PermissionDenied,
)
from kb.api.channel_outbound import ChannelSender
from kb.api.channels import (
    SUPPORTED_CHANNELS,
    ChannelSignatureError,
    parse_channel_payload,
    verify_channel_signature,
)
from kb.api.chat_service import ChatService, ChatStreamEvent
from kb.api.portal_ui import PORTAL_HTML
from kb.api.session_export import PermissionDenied as ExportPermissionDenied
from kb.api.session_export import (
    SessionExportError,
    SessionExportService,
    SessionNotFound,
)
from kb.api.sidebar_ui import SIDEBAR_HTML
from kb.api.user_library import (
    UserLibraryError,
    UserLibraryNotFound,
    UserLibraryService,
)
from kb.governance.ai_compliance import AiComplianceError, AiComplianceService
from kb.governance.feedback import FeedbackError, FeedbackService
from kb.governance.observability import ObservabilityError, ObservabilityService
from kb.governance.rate_limit import RateLimited
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal
from kb.retrieval.diagnostics import RetrievalTraced, diagnose_retrieval

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]
_logger = logging.getLogger(__name__)


def create_app(
    service: ChatService,
    *,
    retrieval: RetrievalTraced | None = None,
    feedback: FeedbackService | None = None,
    observability: ObservabilityService | None = None,
    ai_compliance: AiComplianceService | None = None,
    answer_access: AnswerAccessService | None = None,
    user_library: UserLibraryService | None = None,
    channel_senders: Mapping[str, ChannelSender] | None = None,
    session_export: SessionExportService | None = None,
    channel_signature_env: Mapping[str, str] | None = None,
) -> ASGIApp:
    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "/")

        if method == "GET" and path == "/health":
            await _json(send, 200, {"status": "ok"})
            return

        if method == "GET" and path == "/v1/me":
            await _handle_me(scope, send)
            return

        if method == "GET" and path in {"/", "/portal"}:
            await _html(send, PORTAL_HTML)
            return

        if method == "GET" and path == "/sidebar":
            await _html(send, SIDEBAR_HTML)
            return

        if method == "GET" and path == "/metrics":
            await _handle_metrics(observability, scope, send)
            return

        if method == "GET" and path == "/v1/retrieval/diagnostics/ui":
            await _html(send, _DIAGNOSTICS_UI_HTML)
            return

        if method == "POST" and path == "/v1/ask":
            await _handle_ask(service, scope, receive, send)
            return

        if method == "POST" and path == "/v1/ask/stream":
            await _handle_ask_stream(service, scope, receive, send)
            return

        if method == "POST" and path == "/v1/feedback":
            await _handle_feedback(feedback, scope, receive, send)
            return

        if method == "POST" and path == "/v1/interception-appeals":
            await _handle_interception_appeal(ai_compliance, scope, receive, send)
            return

        if method == "POST" and path == "/v1/retrieval":
            await _handle_open_retrieval(service, retrieval, scope, receive, send)
            return

        if method == "GET" and path.startswith("/v1/answers/"):
            await _handle_answer_lookup(answer_access, scope, send, path)
            return

        if method == "POST" and path.startswith("/v1/channels/"):
            await _handle_channel_webhook(
                service,
                channel_senders,
                channel_signature_env,
                scope,
                receive,
                send,
                path,
            )
            return

        if path in {"/v1/favorites", "/v1/history"} or path.startswith("/v1/favorites/"):
            await _handle_user_library(user_library, scope, receive, send, method, path)
            return

        if method == "GET" and path.startswith("/v1/sessions/") and path.endswith("/export"):
            await _handle_session_export(session_export, scope, send, path)
            return

        if method == "POST" and path == "/v1/retrieval/diagnostics":
            await _handle_retrieval_diagnostics(retrieval, scope, receive, send)
            return

        await _json(send, 404, {"error": "not_found"})

    return app


async def _handle_me(
    scope: dict[str, Any],
    send: Send,
) -> None:
    """身份引导：只读返回网关注入的身份头；缺失即拒绝（I-10）。"""
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal_id = headers.get("x-principal-id")
    if not principal_id:
        await _json(send, 401, {"error": "missing_principal"})
        return
    tenant_id = headers.get("x-tenant-id", "")
    if not tenant_id:
        await _json(send, 400, {"error": "missing_tenant"})
        return
    roles = [role.strip() for role in headers.get("x-roles", "").split(",") if role.strip()]
    await _json(
        send,
        200,
        {
            "principal_id": principal_id,
            "tenant_id": tenant_id,
            "roles": roles,
            "channel": headers.get("x-channel", "api"),
        },
    )


async def _handle_metrics(
    observability: ObservabilityService | None,
    scope: dict[str, Any],
    send: Send,
) -> None:
    if observability is None:
        await _json(send, 503, {"error": "metrics_unavailable"})
        return
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    tenant_id = query.get("tenant_id", ["default"])[0] or "default"
    raw_window = query.get("window_minutes", ["60"])[0]
    try:
        window_minutes = int(raw_window)
        text = await observability.prometheus(tenant_id, window_minutes=window_minutes)
    except (ObservabilityError, ValueError):
        await _json(send, 400, {"error": "invalid_request"})
        return
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/plain; version=0.0.4; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": text.encode("utf-8")})


async def _handle_ask(
    service: ChatService,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
) -> None:
    request = await _read_request(receive, scope)
    if request is None:
        await _json(send, 400, {"error": "invalid_request"})
        return
    principal_id, tenant_id, question, channel, session_id, history, lang = request
    if not principal_id:
        await _json(send, 401, {"error": "missing_principal"})
        return

    ctx = _context(principal_id, channel)
    ask_kwargs: dict[str, Any] = {}
    if lang is not None:
        ask_kwargs["lang"] = lang
    try:
        result = await service.ask(
            ctx,
            tenant_id,
            question,
            session_id=session_id,
            channel=channel,
            history=history,
            **ask_kwargs,
        )
    except RateLimited as exc:
        await _rate_limited(send, exc)
        return
    except Exception:  # noqa: BLE001
        _logger.exception("ask request failed")
        await _json(send, 500, {"error": "internal_error"})
        return

    answer = result.answer
    await _json(
        send,
        200,
        {
            "session_id": result.session_id,
            "query_id": result.query_id,
            "answer_id": result.answer_id,
            "text": answer.text,
            "refused": answer.refused,
            "refusal_reason": answer.refusal_reason,
            "citations": [asdict(citation) for citation in answer.citations],
        },
    )


async def _handle_ask_stream(
    service: ChatService,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
) -> None:
    request = await _read_request(receive, scope)
    if request is None:
        await _json(send, 400, {"error": "invalid_request"})
        return
    principal_id, tenant_id, question, channel, session_id, history, lang = request
    if not principal_id:
        await _json(send, 401, {"error": "missing_principal"})
        return

    ctx = _context(principal_id, channel)
    stream_kwargs: dict[str, Any] = {}
    if lang is not None:
        stream_kwargs["lang"] = lang
    stream = service.ask_stream(
        ctx,
        tenant_id,
        question,
        session_id=session_id,
        channel=channel,
        history=history,
        **stream_kwargs,
    )

    # 先取第一个事件：限流/建查询失败时还能返回普通 JSON 错误，而不是半个 SSE。
    try:
        first = await stream.__anext__()
    except StopAsyncIteration:
        await _json(send, 500, {"error": "empty_stream"})
        return
    except RateLimited as exc:
        await _rate_limited(send, exc)
        return
    except Exception:  # noqa: BLE001
        _logger.exception("ask stream failed before first event")
        await _json(send, 500, {"error": "internal_error"})
        return

    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"text/event-stream; charset=utf-8"),
                (b"cache-control", b"no-cache"),
            ],
        }
    )
    await _sse(send, first)
    try:
        async for event in stream:
            await _sse(send, event)
    except Exception:  # noqa: BLE001
        _logger.exception("ask stream failed after first event")
        await _sse_event(send, "error", {"error": "internal_error"})
    finally:
        await stream.aclose()
        await send({"type": "http.response.body", "body": b"", "more_body": False})


async def _handle_open_retrieval(
    service: ChatService,
    retrieval: RetrievalTraced | None,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
) -> None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal = headers.get("x-principal-id")
    if not principal:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if retrieval is None:
        await _json(send, 503, {"error": "retrieval_unavailable"})
        return
    try:
        payload = json.loads(await _read_body(receive) or b"{}")
        tenant_id = str(payload["tenant_id"])
        question = str(payload["question"])
        k = payload.get("k")
        if k is not None:
            k = int(k)
    except (KeyError, TypeError, ValueError):
        await _json(send, 400, {"error": "invalid_request"})
        return
    channel = headers.get("x-channel", "api")
    ctx = _context(principal, channel)
    try:
        await service.enforce_rate_limit(
            ctx,
            tenant_id,
            channel=channel,
            session_id=headers.get("x-session-id", "retrieval"),
        )
    except RateLimited as exc:
        await _rate_limited(send, exc)
        return
    try:
        results, _trace = await retrieval.retrieve_with_trace(ctx, question, k=k)
    except Exception:  # noqa: BLE001
        await _json(send, 500, {"error": "internal_error"})
        return
    await _json(
        send,
        200,
        {
            "results": [
                {
                    "chunk_id": item.record.chunk_id,
                    "doc_id": item.record.doc_id,
                    "title": item.record.title,
                    "content": item.record.content,
                    "score": item.score,
                    "page_no": item.record.page_no,
                    "section_path": item.record.section_path,
                }
                for item in results
            ]
        },
    )


async def _handle_answer_lookup(
    answer_access: AnswerAccessService | None,
    scope: dict[str, Any],
    send: Send,
    path: str,
) -> None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal = headers.get("x-principal-id")
    if not principal:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if answer_access is None:
        await _json(send, 503, {"error": "answer_lookup_unavailable"})
        return
    answer_id = path[len("/v1/answers/") :]
    if not answer_id or "/" in answer_id:
        await _json(send, 404, {"error": "not_found"})
        return
    tenant_id = headers.get("x-tenant-id", "")
    if not tenant_id:
        await _json(send, 400, {"error": "missing_tenant"})
        return
    roles = [r.strip() for r in headers.get("x-roles", "").split(",") if r.strip()]
    try:
        data = await answer_access.get(tenant_id, answer_id, principal, roles=roles)
    except AnswerNotFound:
        await _json(send, 404, {"error": "answer_not_found"})
        return
    except PermissionDenied:
        await _json(send, 403, {"error": "forbidden"})
        return
    await _json(send, 200, data)


async def _handle_channel_webhook(
    service: ChatService,
    channel_senders: Mapping[str, ChannelSender] | None,
    channel_signature_env: Mapping[str, str] | None,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
    path: str,
) -> None:
    parts = path.strip("/").split("/")
    if len(parts) != 4 or parts[0:2] != ["v1", "channels"] or parts[3] != "webhook":
        await _json(send, 404, {"error": "not_found"})
        return
    channel = parts[2]
    if channel not in SUPPORTED_CHANNELS:
        await _json(send, 404, {"error": "unknown_channel"})
        return
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    raw_body = await _read_body(receive)
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    try:
        verify_channel_signature(
            channel,
            headers=headers,
            query=query,
            raw_body=raw_body,
            environ=channel_signature_env,
        )
    except ChannelSignatureError:
        await _json(send, 401, {"error": "invalid_signature"})
        return
    try:
        payload = json.loads(raw_body or b"{}")
        message = parse_channel_payload(channel, payload)
    except (ValueError, TypeError):
        await _json(send, 400, {"error": "invalid_request"})
        return
    tenant_id = headers.get("x-tenant-id") or str(payload.get("tenant_id") or "")
    if not tenant_id:
        await _json(send, 400, {"error": "missing_tenant"})
        return
    ctx = _context(message.principal_id, channel)
    session_id = headers.get("x-session-id") or payload.get("session_id")
    try:
        result = await service.ask(
            ctx,
            tenant_id,
            message.question,
            session_id=str(session_id) if session_id else None,
            channel=channel,
        )
    except RateLimited as exc:
        await _rate_limited(send, exc)
        return
    except Exception:  # noqa: BLE001
        await _json(send, 500, {"error": "internal_error"})
        return
    reply_sent = False
    reply_error: str | None = None
    sender = channel_senders.get(channel) if channel_senders else None
    if sender is not None:
        try:
            sender.send(message.principal_id, result.answer.text)
            reply_sent = True
        except Exception as exc:  # noqa: BLE001 - 回推失败仍返回已生成的答案
            reply_error = f"{type(exc).__name__}: {exc}"
    payload_out: dict[str, object] = {
        "channel": channel,
        "session_id": result.session_id,
        "query_id": result.query_id,
        "answer_id": result.answer_id,
        "text": result.answer.text,
        "refused": result.answer.refused,
        "citations": [asdict(citation) for citation in result.answer.citations],
        "reply_sent": reply_sent,
    }
    if reply_error is not None:
        payload_out["reply_error"] = reply_error
    await _json(send, 200, payload_out)


async def _handle_user_library(
    user_library: UserLibraryService | None,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
    method: str,
    path: str,
) -> None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal = headers.get("x-principal-id")
    if not principal:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if user_library is None:
        await _json(send, 503, {"error": "user_library_unavailable"})
        return
    tenant_id = headers.get("x-tenant-id", "")
    roles = [r.strip() for r in headers.get("x-roles", "").split(",") if r.strip()]
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    try:
        if method == "GET" and path == "/v1/history":
            limit = int(query.get("limit", ["50"])[0])
            if not tenant_id:
                await _json(send, 400, {"error": "missing_tenant"})
                return
            items = await user_library.history(tenant_id, principal, limit=limit)
            await _json(send, 200, {"history": items})
            return
        if method == "GET" and path == "/v1/favorites":
            if not tenant_id:
                await _json(send, 400, {"error": "missing_tenant"})
                return
            favorites = await user_library.list_favorites(tenant_id, principal)
            await _json(send, 200, {"favorites": [f.to_dict() for f in favorites]})
            return
        if method == "POST" and path == "/v1/favorites":
            body = json.loads(await _read_body(receive) or b"{}")
            resolved_tenant = tenant_id or str(body.get("tenant_id") or "")
            answer_id = str(body.get("answer_id") or "")
            if not resolved_tenant or not answer_id:
                await _json(send, 400, {"error": "invalid_request"})
                return
            favorite = await user_library.add_favorite(
                resolved_tenant, principal, answer_id, roles=roles
            )
            await _json(send, 200, {"favorite": favorite.to_dict()})
            return
        if method == "DELETE" and path.startswith("/v1/favorites/"):
            answer_id = path[len("/v1/favorites/") :]
            if not tenant_id:
                await _json(send, 400, {"error": "missing_tenant"})
                return
            deleted = await user_library.remove_favorite(tenant_id, principal, answer_id)
            await _json(send, 200, {"deleted": deleted})
            return
        await _json(send, 404, {"error": "not_found"})
    except UserLibraryNotFound:
        await _json(send, 404, {"error": "answer_not_found"})
    except PermissionDenied:
        await _json(send, 403, {"error": "forbidden"})
    except Exception as exc:  # noqa: BLE001
        if exc.__class__.__name__ == "SettingsWriteDenied":
            await _json(send, 403, {"error": "forbidden"})
            return
        if isinstance(exc, (UserLibraryError, ValueError)):
            await _json(send, 400, {"error": "invalid_request"})
            return
        raise


async def _handle_session_export(
    session_export: SessionExportService | None,
    scope: dict[str, Any],
    send: Send,
    path: str,
) -> None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal = headers.get("x-principal-id")
    if not principal:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if session_export is None:
        await _json(send, 503, {"error": "export_unavailable"})
        return
    tenant_id = headers.get("x-tenant-id", "")
    if not tenant_id:
        await _json(send, 400, {"error": "missing_tenant"})
        return
    rest = path[len("/v1/sessions/") : -len("/export")]
    if not rest or "/" in rest:
        await _json(send, 404, {"error": "not_found"})
        return
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    fmt = query.get("format", ["markdown"])[0]
    roles = [r.strip() for r in headers.get("x-roles", "").split(",") if r.strip()]
    try:
        content_type, body = await session_export.export(
            tenant_id, rest, principal, roles=roles, fmt=fmt
        )
    except SessionNotFound:
        await _json(send, 404, {"error": "session_not_found"})
        return
    except ExportPermissionDenied:
        await _json(send, 403, {"error": "forbidden"})
        return
    except (SessionExportError, ValueError):
        await _json(send, 400, {"error": "invalid_request"})
        return
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", content_type.encode("latin-1"))],
        }
    )
    await send({"type": "http.response.body", "body": body.encode("utf-8")})


async def _handle_interception_appeal(
    compliance: AiComplianceService | None,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
) -> None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal_id = headers.get("x-principal-id")
    if not principal_id:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if compliance is None:
        await _json(send, 503, {"error": "compliance_unavailable"})
        return
    try:
        payload = json.loads(await _read_body(receive) or b"{}")
        tenant_id = str(payload["tenant_id"])
        query_id = str(payload["query_id"])
        reason = str(payload["reason"])
    except (KeyError, TypeError, ValueError):
        await _json(send, 400, {"error": "invalid_request"})
        return
    try:
        await compliance.submit_appeal(tenant_id, query_id, principal_id, reason)
    except AiComplianceError as exc:
        await _json(send, 400, {"error": "invalid_appeal", "message": str(exc)})
        return
    await _json(send, 200, {"status": "recorded"})


async def _handle_feedback(
    feedback: FeedbackService | None,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
) -> None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    principal_id = headers.get("x-principal-id")
    if not principal_id:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if feedback is None:
        await _json(send, 503, {"error": "feedback_unavailable"})
        return
    try:
        payload = json.loads(await _read_body(receive) or b"{}")
        tenant_id = str(payload["tenant_id"])
        answer_id = str(payload["answer_id"])
        rating_raw = payload["rating"]
        if isinstance(rating_raw, bool):
            raise ValueError("rating 非法")
        rating = int(rating_raw)
        reason = payload.get("reason")
        if reason is not None:
            reason = str(reason)
    except (KeyError, TypeError, ValueError):
        await _json(send, 400, {"error": "invalid_request"})
        return
    try:
        record = await feedback.submit(tenant_id, answer_id, principal_id, rating, reason)
    except FeedbackError as exc:
        await _json(send, 400, {"error": "invalid_feedback", "message": str(exc)})
        return
    await _json(send, 200, {"feedback": record.to_dict()})


async def _handle_retrieval_diagnostics(
    retrieval: RetrievalTraced | None,
    scope: dict[str, Any],
    receive: Receive,
    send: Send,
) -> None:
    request = await _read_request(receive, scope)
    if request is None:
        await _json(send, 400, {"error": "invalid_request"})
        return
    principal_id, _tenant_id, question, channel, _session_id, history, _lang = request
    if not principal_id:
        await _json(send, 401, {"error": "missing_principal"})
        return
    if retrieval is None:
        await _json(send, 503, {"error": "diagnostics_unavailable"})
        return
    ctx = _context(principal_id, channel)
    try:
        payload = await diagnose_retrieval(
            retrieval, ctx, question, now=datetime.now(UTC), history=history
        )
    except Exception:  # noqa: BLE001
        await _json(send, 500, {"error": "internal_error"})
        return
    await _json(send, 200, payload)


def _context(principal_id: str, channel: str) -> DelegationContext:
    now = datetime.now(UTC)
    return DelegationContext(
        principal=Principal(type="user", id=principal_id),
        actor=None,
        scope=FULL_SCOPE,
        assurance_level="L2",
        expires_at=now + timedelta(minutes=5),
        evidence={"channel": channel, "auth": "gateway"},
    )


async def _read_request(
    receive: Receive, scope: dict[str, Any]
) -> tuple[str | None, str, str, str, str | None, tuple[str, ...], str | None] | None:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    body = await _read_body(receive)
    try:
        payload = json.loads(body or b"{}")
        tenant_id = str(payload["tenant_id"])
        question = str(payload["question"])
    except (KeyError, TypeError, ValueError):
        return None
    history_raw = payload.get("history", [])
    if not isinstance(history_raw, list) or not all(isinstance(item, str) for item in history_raw):
        return None
    raw_lang = payload.get("lang")
    lang = raw_lang if raw_lang in {"zh", "en"} else None
    return (
        headers.get("x-principal-id"),
        tenant_id,
        question,
        headers.get("x-channel", "api"),
        headers.get("x-session-id"),
        tuple(history_raw),
        lang,
    )


async def _read_body(receive: Receive) -> bytes:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] == "http.request":
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
    return b"".join(chunks)


async def _rate_limited(send: Send, exc: RateLimited) -> None:
    decision = exc.decision
    await _json(
        send,
        429,
        {
            "error": "rate_limited",
            "reason": decision.reason,
            "retry_after_seconds": decision.retry_after_seconds,
            "message": "请求过于频繁，请稍后重试。",
        },
        headers=[(b"retry-after", str(decision.retry_after_seconds).encode("latin-1"))],
    )


async def _sse(send: Send, event: ChatStreamEvent) -> None:
    if event.kind == "sentence":
        await _sse_event(
            send,
            "sentence",
            {
                "sentence_index": event.sentence_index,
                "text": event.text,
                "citations": [asdict(citation) for citation in event.citations],
            },
        )
    elif event.kind == "refusal":
        await _sse_event(send, "refusal", {"text": event.text})
    elif event.kind == "done":
        await _sse_event(
            send,
            "done",
            {
                "session_id": event.session_id,
                "query_id": event.query_id,
                "answer_id": event.answer_id,
                "refused": event.refused,
                "citations": [asdict(citation) for citation in event.citations],
            },
        )
    else:
        await _sse_event(send, "error", {"error": event.error or "internal_error"})


async def _sse_event(send: Send, event: str, payload: dict[str, object]) -> None:
    data = json.dumps(payload, ensure_ascii=False)
    body = f"event: {event}\ndata: {data}\n\n".encode()
    await send({"type": "http.response.body", "body": body, "more_body": True})


async def _html(send: Send, content: str) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/html; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": content.encode("utf-8")})


_DIAGNOSTICS_UI_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>检索诊断面板</title>
<style>body{font-family:sans-serif;margin:16px}
table{border-collapse:collapse;margin:8px 0}
td,th{border:1px solid #ccc;padding:2px 6px;font-size:12px}
pre{background:#f6f6f6;padding:8px}</style>
</head>
<body>
<h1>检索诊断面板（FR-04-12）</h1>
<div>
<label>principal <input id="principal" value="alice"></label>
<label>channel <input id="channel" value="api"></label>
<label>tenant <input id="tenant" value="default"></label>
</div>
<div><label>问题 <input id="question" size="60" value="报销标准是什么？"></label></div>
<div><label>历史提问（每行一条，用于回放改写/指代）<br>
<textarea id="history" rows="3" cols="80"></textarea></label></div>
<button id="run">回放完整链路</button>
<pre id="status"></pre>
<div id="panel"></div>
<script>
const $ = (id) => document.getElementById(id);
function el(tag, text) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = String(text);
  return n;
}
function renderTable(title, rows) {
  const wrap = el("div");
  wrap.appendChild(el("h3", title));
  const table = el("table");
  const head = el("tr");
  for (const c of ["chunk_id", "doc_id", "score"]) head.appendChild(el("th", c));
  table.appendChild(head);
  for (const row of rows) {
    const tr = el("tr");
    for (const c of [row.chunk_id, row.doc_id, row.score]) tr.appendChild(el("td", c));
    table.appendChild(tr);
  }
  wrap.appendChild(table);
  return wrap;
}
function render(data) {
  const panel = $("panel");
  panel.replaceChildren();
  const q = data.query;
  const qsec = el("div");
  qsec.appendChild(el("h2", "查询理解 / 改写"));
  const qtab = el("table");
  const qrows = [
    ["original", q.original], ["normalized", q.normalized], ["rewritten", q.rewritten],
    ["intent", q.intent], ["lang", q.lang], ["is_follow_up", q.is_follow_up],
    ["time_expressions", JSON.stringify(q.time_expressions)],
  ];
  for (const [k, v] of qrows) {
    const tr = el("tr");
    tr.appendChild(el("th", k));
    tr.appendChild(el("td", v));
    qtab.appendChild(tr);
  }
  qsec.appendChild(qtab);
  panel.appendChild(qsec);

  const r = data.retrieval;
  panel.appendChild(el("h2", "检索链路"));
  panel.appendChild(el("pre", JSON.stringify({
    cache_hit: r.cache_hit, fusion: r.fusion,
    revalidation_rejected: r.revalidation_rejected,
    rerank_enabled: r.rerank.enabled,
  }, null, 2)));
  for (const [title, key] of [
    ["BM25 召回", "bm25"], ["向量召回", "vector"],
    ["融合后候选", "fused"], ["最终结果", "results"],
  ]) {
    panel.appendChild(renderTable(title, r[key] || []));
  }
  const rsec = el("div");
  rsec.appendChild(el("h3", "重排前 → 重排后"));
  rsec.appendChild(el("div", "before: " + (r.rerank.before || []).join(", ")));
  rsec.appendChild(el("div", "after: " + (r.rerank.after || []).join(", ")));
  panel.appendChild(rsec);
}
$("run").onclick = async () => {
  const payload = {
    tenant_id: $("tenant").value,
    question: $("question").value,
    history: $("history").value.split("\\n").map((s) => s.trim()).filter(Boolean),
  };
  const res = await fetch("/v1/retrieval/diagnostics", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-principal-id": $("principal").value,
      "x-channel": $("channel").value,
    },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  $("status").textContent = res.status === 200 ? "回放完成" : JSON.stringify(data);
  if (res.status !== 200) {
    $("panel").replaceChildren();
    return;
  }
  render(data);
};
</script>
</body>
</html>
"""


async def _json(
    send: Send,
    status: int,
    payload: dict[str, object],
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    response_headers = [(b"content-type", b"application/json; charset=utf-8")]
    if headers:
        response_headers.extend(headers)
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": response_headers,
        }
    )
    await send({"type": "http.response.body", "body": body})


__all__ = ["ASGIApp", "create_app"]
