"""管理面评测与质量运营 API —— FR-10。

- GET  /admin/eval/sets                     评测集列表
- POST /admin/eval/sets                     创建评测集（name / version）
- GET  /admin/eval/sets/{set_id}            评测集与用例
- POST /admin/eval/sets/{set_id}/cases      新增用例（强制 PII 脱敏）
- POST /admin/eval/sets/{set_id}/cases/from-feedback  从点踩反馈生成用例
- POST /admin/eval/sets/{set_id}/run        一键跑批
- GET  /admin/eval/runs/{run_id}            查看评测结果
- GET  /admin/eval/compare                  回归对比（baseline / candidate）

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得执行写操作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

from kb.governance.evaluation_ops import (
    EvaluationError,
    EvaluationNotFound,
    EvaluationService,
)
from kb.governance.settings_service import (
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

DEFAULT_EVAL_WRITERS = frozenset({ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN})
DEFAULT_EVAL_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)
_BASE = "/admin/eval"


def create_admin_eval_app(
    service: EvaluationService,
    *,
    writers: frozenset[str] = DEFAULT_EVAL_WRITERS,
    readers: frozenset[str] = DEFAULT_EVAL_READERS,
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
            if path == _BASE + "/sets" and method == "GET":
                sets = await service.list_sets(tenant_id)
                await _json(send, 200, {"sets": [item.to_dict() for item in sets]})
                return
            if path == _BASE + "/sets" and method == "POST":
                body = await _read_body(receive)
                created = await service.create_set(
                    tenant_id,
                    name=body.get("name"),  # type: ignore[arg-type]
                    version=body.get("version"),  # type: ignore[arg-type]
                )
                await _json(send, 201, {"set": created.to_dict()})
                return
            if path == _BASE + "/compare" and method == "GET":
                query = _query(scope)
                baseline = _first(query, "baseline")
                candidate = _first(query, "candidate")
                if not baseline or not candidate:
                    await _json(send, 400, {"error": "invalid_request"})
                    return
                max_drop = _float_param(query, "max_drop", 0.02)
                report = await service.compare(
                    tenant_id, baseline, candidate, max_drop=max_drop
                )
                await _json(send, 200, report.to_dict())
                return
            if path.startswith(_BASE + "/runs/") and method == "GET":
                run_id = path[len(_BASE + "/runs/") :]
                run = await service.get_run(tenant_id, run_id)
                await _json(send, 200, {"run": run.to_dict()})
                return
            if path.startswith(_BASE + "/sets/"):
                rest = path[len(_BASE + "/sets/") :]
                set_id, _, suffix = rest.partition("/")
                if not suffix and method == "GET":
                    eval_set = await service.get_set(tenant_id, set_id)
                    cases = [
                        item.to_dict()
                        for item in await service.list_cases(tenant_id, set_id)
                    ]
                    await _json(
                        send, 200, {"set": eval_set.to_dict(), "cases": cases}
                    )
                    return
                if suffix == "cases" and method == "POST":
                    body = await _read_body(receive)
                    chunks = _chunks(body.get("expected_chunk_ids", []))
                    expected_answer = body.get("expected_answer")
                    if expected_answer is not None and not isinstance(expected_answer, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    scenario = body.get("scenario")
                    if scenario is not None and not isinstance(scenario, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    case = await service.add_case(
                        tenant_id,
                        set_id,
                        question=body.get("question"),  # type: ignore[arg-type]
                        expected_answer=expected_answer,
                        expected_chunk_ids=chunks,
                        scenario=scenario,
                    )
                    await _json(send, 201, {"case": case.to_dict()})
                    return
                if suffix == "cases/from-feedback" and method == "POST":
                    body = await _read_body(receive)
                    feedback_id = body.get("feedback_id")
                    if not isinstance(feedback_id, str) or not feedback_id:
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    chunks = _chunks(body.get("expected_chunk_ids", []))
                    scenario = body.get("scenario")
                    if scenario is not None and not isinstance(scenario, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    case = await service.add_case_from_feedback(
                        tenant_id,
                        set_id,
                        feedback_id,
                        expected_chunk_ids=chunks,
                        scenario=scenario,
                    )
                    await _json(send, 201, {"case": case.to_dict()})
                    return
                if suffix == "run" and method == "POST":
                    body = await _read_body(receive)
                    label = body.get("label", "")
                    if not isinstance(label, str):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    params = body.get("params", {})
                    if not isinstance(params, dict):
                        await _json(send, 400, {"error": "invalid_request"})
                        return
                    run = await service.run(
                        tenant_id,
                        set_id,
                        ctx=_context(principal, headers.get("x-channel", "admin")),
                        label=label,
                        params=params,
                    )
                    await _json(send, 200, {"run": run.to_dict()})
                    return
            await _json(send, 404, {"error": "not_found"})
        except EvaluationNotFound:
            await _json(send, 404, {"error": "not_found"})
        except (EvaluationError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})

    return app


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


def _chunks(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)) or not all(isinstance(x, str) for x in value):
        raise ValueError("expected_chunk_ids 必须是字符串列表")
    return list(value)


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


def _float_param(query: Mapping[str, list[str]], key: str, default: float) -> float:
    raw = _first(query, key)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{key} 必须是数字") from exc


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
    "DEFAULT_EVAL_READERS",
    "DEFAULT_EVAL_WRITERS",
    "create_admin_eval_app",
]
