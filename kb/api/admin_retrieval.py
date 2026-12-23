"""管理面检索设置 API —— 权威文档标记（FR-04-11）与参数调优（FR-04-13）。

- GET /admin/settings/retrieval   当前管理员显式覆盖值
- PUT /admin/settings/retrieval   管理员提交变更（即时生效）

身份只接受显式 `x-principal-id`、`x-roles` 与 `x-tenant-id`；缺失即拒绝（I-10）。
Agent 不得通过 PUT 执行管理动作（A-13 / NG-4 / NG-7）。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from kb.governance.retrieval_settings import RetrievalSettingsError, RetrievalSettingsService
from kb.governance.settings_service import SettingsWriteDenied

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]

SETTINGS_PATH = "/admin/settings/retrieval"
PROMOTE_PATH = "/admin/settings/retrieval/promote"
DISCARD_PATH = "/admin/settings/retrieval/discard"
UI_PATH = "/admin/settings/retrieval/ui"


def create_admin_retrieval_app(service: RetrievalSettingsService) -> ASGIApp:
    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        if method == "GET" and path == UI_PATH:
            await _html(send, _UI_HTML)
            return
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

        try:
            if method == "GET" and path == SETTINGS_PATH:
                values = await service.overrides_for(roles, tenant_id)
                staged = await service.staged_for(roles, tenant_id)
                await _json(send, 200, {"values": values, "staged": staged})
                return
            if method == "PUT" and path == SETTINGS_PATH:
                if await _reject_agent(send, headers):
                    return
                body = await _read_body(receive)
                updates = body.get("updates")
                if not isinstance(updates, dict):
                    await _json(send, 400, {"error": "invalid_updates"})
                    return
                rollout_percent = body.get("rollout_percent", 100)
                values = await service.update(
                    roles,
                    tenant_id,
                    updates,
                    updated_by=principal,
                    rollout_percent=rollout_percent,  # type: ignore[arg-type]
                )
                staged = await service.staged_for(roles, tenant_id)
                await _json(send, 200, {"values": values, "staged": staged})
                return
            if method == "POST" and path == PROMOTE_PATH:
                if await _reject_agent(send, headers):
                    return
                values = await service.promote(roles, tenant_id, updated_by=principal)
                await _json(send, 200, {"values": values})
                return
            if method == "POST" and path == DISCARD_PATH:
                if await _reject_agent(send, headers):
                    return
                await service.discard(roles, tenant_id)
                await _json(send, 200, {"staged": None})
                return
            await _json(send, 404, {"error": "not_found"})
        except SettingsWriteDenied:
            await _json(send, 403, {"error": "forbidden"})
        except (RetrievalSettingsError, ValueError):
            await _json(send, 400, {"error": "invalid_settings"})

    return app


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


async def _html(send: Send, content: str) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/html; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": content.encode("utf-8")})


async def _reject_agent(send: Send, headers: Mapping[str, str]) -> bool:
    if headers.get("x-actor-type", "human").lower() != "agent":
        return False
    await _json(
        send,
        403,
        {
            "error": "agent_execution_forbidden",
            "message": "Agent 只能提交提案，不能直接执行管理动作",
        },
    )
    return True


_UI_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>检索参数配置</title></head>
<body>
<h1>检索参数 / 术语表配置（FR-08-11 / FR-08-04）</h1>
<label>principal <input id="principal" value="admin"></label>
<label>roles <input id="roles" value="system_admin"></label>
<label>tenant <input id="tenant" value="default"></label>
<h2>参数</h2>
<label>fusion <select id="fusion"><option>weighted</option><option>rrf</option></select></label>
<label>bm25_weight <input id="bm25_weight" type="number" step="0.01" value="0.65"></label>
<label>vector_weight <input id="vector_weight" type="number" step="0.01" value="0.35"></label>
<label>top_k <input id="top_k" type="number" value="10"></label>
<label>min_score <input id="min_score" type="number" step="0.01" value="0"></label>
<label>temperature（0-2） <input id="temperature" type="number" step="0.1" value="0"></label>
<label>max_tokens（留空不传） <input id="max_tokens" type="number" min="1"></label>
<label>authoritative_doc_ids（逗号分隔） <input id="authoritative_doc_ids"></label>
<label>rollout_percent（1-99 灰度；100 直接生效）
  <input id="rollout_percent" type="number" min="1" max="100" value="100"></label>
<h2>术语表</h2>
<label>term_glossary（JSON 对象）
  <textarea id="term_glossary" rows="4">{"报销": ["费用报销"]}</textarea></label>
<div>
  <button id="load">读取</button>
  <button id="save">保存</button>
  <button id="promote">发布灰度</button>
  <button id="discard">丢弃灰度</button>
</div>
<pre id="out"></pre>
<script>
const $ = (id) => document.getElementById(id);
const headers = () => ({
  "content-type": "application/json",
  "x-principal-id": $("principal").value,
  "x-roles": $("roles").value,
  "x-tenant-id": $("tenant").value,
});
const base = "/admin/settings/retrieval";
async function call(method, path, body) {
  const res = await fetch(path, {
    method, headers: headers(), body: body ? JSON.stringify(body) : undefined,
  });
  $("out").textContent = JSON.stringify(await res.json(), null, 2);
}
$("load").onclick = () => call("GET", base);
$("save").onclick = () => {
  const updates = {
    "retrieval.fusion": $("fusion").value,
    "retrieval.bm25_weight": Number($("bm25_weight").value),
    "retrieval.vector_weight": Number($("vector_weight").value),
    "retrieval.top_k": Number($("top_k").value),
    "retrieval.min_score": Number($("min_score").value),
    "retrieval.authoritative_doc_ids": $("authoritative_doc_ids").value
      .split(",").map((s) => s.trim()).filter(Boolean),
    "retrieval.term_glossary": JSON.parse($("term_glossary").value),
    "generation.temperature": Number($("temperature").value),
  };
  if ($("max_tokens").value !== "") {
    updates["generation.max_tokens"] = Number($("max_tokens").value);
  }
  call("PUT", base, { updates, rollout_percent: Number($("rollout_percent").value) });
};
$("promote").onclick = () => call("POST", base + "/promote");
$("discard").onclick = () => call("POST", base + "/discard");
</script>
</body>
</html>
"""


__all__ = [
    "ASGIApp",
    "DISCARD_PATH",
    "PROMOTE_PATH",
    "SETTINGS_PATH",
    "UI_PATH",
    "create_admin_retrieval_app",
]
