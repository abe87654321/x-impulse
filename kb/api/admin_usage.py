"""管理面用量分析看板 API —— FR-08-10。

- GET /admin/usage      按时间 / 部门 / 场景维度聚合用量指标
- GET /admin/usage/ui   单页看板（手填身份请求头）

身份只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id`；缺失即拒绝（I-10）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

from kb.governance.settings_service import (
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)
from kb.governance.usage_analytics import UsageAnalyticsError, UsageAnalyticsService

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

DEFAULT_USAGE_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)
UI_PATH = "/admin/usage/ui"


def create_admin_usage_app(
    service: UsageAnalyticsService,
    *,
    readers: frozenset[str] = DEFAULT_USAGE_READERS,
) -> ASGIApp:
    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        if method == "GET" and path == UI_PATH:
            await _html(send, _UI_HTML)
            return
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
        if method != "GET" or path != "/admin/usage":
            await _json(send, 404, {"error": "not_found"})
            return
        try:
            query = _query(scope)
            report = await service.overview(
                tenant_id,
                start=_parse_time(_first(query, "from"), "from"),
                end=_parse_time(_first(query, "to"), "to"),
                group_by=_first(query, "group_by"),
                department=_first(query, "department"),
                scenario=_first(query, "scenario"),
            )
        except (UsageAnalyticsError, ValueError):
            await _json(send, 400, {"error": "invalid_request"})
            return
        await _json(send, 200, report.to_dict())

    return app


def _parse_time(raw: str | None, name: str) -> datetime | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{name} 不是合法时间") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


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


async def _html(send: Send, content: str) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/html; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": content.encode("utf-8")})


_UI_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>用量分析看板</title>
<style>body{font-family:sans-serif;margin:16px}
table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:2px 6px}</style></head>
<body>
<h1>用量分析看板（FR-08-10）</h1>
<div>
<label>principal <input id="principal" value="admin"></label>
<label>roles <input id="roles" value="knowledge_admin"></label>
<label>tenant <input id="tenant" value="default"></label>
</div>
<div>
<label>from <input id="from" placeholder="2026-01-01T00:00:00Z"></label>
<label>to <input id="to"></label>
<label>group_by <select id="group_by">
  <option value="">不分组</option><option>day</option>
  <option>department</option><option>scenario</option><option>intent</option>
</select></label>
<label>department <input id="department"></label>
<label>scenario <input id="scenario"></label>
<button id="run">查询</button>
</div>
<pre id="summary"></pre>
<table id="rows"></table>
<script>
const $ = (id) => document.getElementById(id);
$("run").onclick = async () => {
  const params = new URLSearchParams();
  for (const key of ["from", "to", "group_by", "department", "scenario"]) {
    if ($(key).value) params.set(key, $(key).value);
  }
  const res = await fetch("/admin/usage?" + params.toString(), {
    headers: {
      "x-principal-id": $("principal").value,
      "x-roles": $("roles").value,
      "x-tenant-id": $("tenant").value,
    },
  });
  const data = await res.json();
  $("summary").textContent = JSON.stringify(data.summary || data, null, 2);
  const table = $("rows");
  table.replaceChildren();
  const cols = ["key", "questions", "active_users", "resolved_rate", "refused",
    "downvotes", "upvotes", "expert_consultations", "avg_latency_ms"];
  const head = document.createElement("tr");
  for (const c of cols) {
    const th = document.createElement("th");
    th.textContent = c;
    head.appendChild(th);
  }
  table.appendChild(head);
  for (const row of data.rows || []) {
    const tr = document.createElement("tr");
    for (const c of cols) {
      const td = document.createElement("td");
      td.textContent = row[c];
      tr.appendChild(td);
    }
    table.appendChild(tr);
  }
};
</script>
</body>
</html>
"""


__all__ = [
    "ASGIApp",
    "DEFAULT_USAGE_READERS",
    "UI_PATH",
    "create_admin_usage_app",
]
