"""管理面线上抽检 API —— FR-10-04。

- GET  /admin/review/config           当前抽检比例
- PUT  /admin/review/config           设置抽检比例（0..1）
- GET  /admin/review/samples          抽检样本列表
- GET  /admin/review/samples/{id}     单条样本
- POST /admin/review/samples/{id}/review 人工评审（1..5 分）
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs

from kb.governance.online_review import (
    OnlineReviewError,
    OnlineReviewNotFound,
    OnlineSamplingService,
)
from kb.governance.settings_service import SettingsWriteDenied

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]


def create_admin_review_app(service: OnlineSamplingService) -> ASGIApp:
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
        if method != "GET" and headers.get("x-actor-type", "human").lower() == "agent":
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
            if path == "/admin/review/config" and method == "GET":
                await _json(
                    send,
                    200,
                    {
                        "sample_rate": await service.sample_rate_for(tenant_id)
                    },
                )
                return
            if path == "/admin/review/config" and method == "PUT":
                body = await _read_body(receive)
                if set(body) != {"sample_rate"}:
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                rate = await service.update_sample_rate(
                    roles, tenant_id, body["sample_rate"], updated_by=principal
                )
                await _json(send, 200, {"sample_rate": rate})
                return
            if path == "/admin/review/samples" and method == "GET":
                query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
                samples = await service.list_samples(
                    roles,
                    tenant_id,
                    status=query.get("status", [None])[0],
                    limit=_int_param(query, "limit", 100),
                    offset=_int_param(query, "offset", 0),
                )
                await _json(
                    send, 200, {"samples": [item.to_dict() for item in samples]}
                )
                return
            if path.startswith("/admin/review/samples/"):
                rest = path[len("/admin/review/samples/") :]
                if method == "POST" and rest.endswith("/review"):
                    sample_id = rest[: -len("/review")]
                    body = await _read_body(receive)
                    sample = await service.review_sample(
                        roles,
                        tenant_id,
                        sample_id,
                        body.get("score"),
                        body.get("note"),
                        reviewer_id=principal,
                    )
                    await _json(send, 200, {"sample": sample.to_dict()})
                    return
                if method == "GET" and "/" not in rest:
                    sample = await service.get_sample(roles, tenant_id, rest)
                    await _json(send, 200, {"sample": sample.to_dict()})
                    return
            await _json(send, 404, {"error": "not_found"})
        except OnlineReviewNotFound:
            await _json(send, 404, {"error": "sample_not_found"})
        except SettingsWriteDenied:
            await _json(send, 403, {"error": "forbidden"})
        except (OnlineReviewError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})

    return app


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }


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


__all__ = ["ASGIApp", "create_admin_review_app"]
