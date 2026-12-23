"""管理面知识源 API：增删改查、角色与 agent 限制（FR-08-01）。"""

from __future__ import annotations

import json

from kb.api.admin_sources import create_admin_sources_app


class _FakeRegistry:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, object]] = {}

    async def create(self, tenant_id, **kwargs):  # noqa: ANN001, ANN201
        from kb.ingestion.source_registry import SourceAlreadyExistsError, SourceRecord

        source_id = str(kwargs["source_id"])
        if source_id in self.items:
            raise SourceAlreadyExistsError(source_id)
        record = SourceRecord(
            source_id=source_id,
            tenant_id=tenant_id,
            source_type=str(kwargs["source_type"]),
            display_name=str(kwargs["display_name"]),
            config=dict(kwargs.get("config") or {}),
            capabilities={},
            sync_policy=str(kwargs.get("sync_policy", "scheduled")),
            sync_interval_sec=kwargs.get("sync_interval_sec"),
            scope_rules=dict(kwargs.get("scope_rules") or {}),
            trust_tier=str(kwargs.get("trust_tier", "internal")),
            audience=str(kwargs.get("audience", "internal_only")),
            status="active",
            authorization_basis=kwargs.get("authorization_basis"),
            usage_scope=kwargs.get("usage_scope"),
        )
        self.items[source_id] = record.to_dict()
        return record

    async def list(self, tenant_id):  # noqa: ANN001, ANN201
        return [_record(item) for item in self.items.values() if item["tenant_id"] == tenant_id]

    async def get(self, tenant_id, source_id):  # noqa: ANN001, ANN201
        item = self.items.get(source_id)
        if item is None or item["tenant_id"] != tenant_id:
            return None
        return _record(item)

    async def update(self, tenant_id, source_id, **kwargs):  # noqa: ANN001, ANN201
        from kb.ingestion.source_registry import SourceNotFoundError

        if source_id not in self.items:
            raise SourceNotFoundError(source_id)
        merged = {**self.items[source_id], **{k: v for k, v in kwargs.items() if v is not None}}
        self.items[source_id] = merged
        return _record(merged)

    async def delete(self, tenant_id, source_id) -> None:
        from kb.ingestion.source_registry import SourceNotFoundError

        if self.items.pop(source_id, None) is None:
            raise SourceNotFoundError(source_id)


def _record(item: dict[str, object]):
    from kb.ingestion.source_registry import SourceRecord

    return SourceRecord(
        source_id=str(item["source_id"]),
        tenant_id=str(item["tenant_id"]),
        source_type=str(item["source_type"]),
        display_name=str(item["display_name"]),
        config=dict(item.get("config") or {}),
        capabilities={},
        sync_policy=str(item["sync_policy"]),
        sync_interval_sec=item.get("sync_interval_sec"),
        scope_rules=dict(item.get("scope_rules") or {}),
        trust_tier=str(item.get("trust_tier", "internal")),
        audience=str(item.get("audience", "internal_only")),
        status=str(item.get("status", "active")),
        authorization_basis=item.get("authorization_basis"),
        usage_scope=item.get("usage_scope"),
    )


async def _call(app, method, path, *, headers=None, body=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [
            (key.encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload)


def _headers(**extra: str) -> dict[str, str]:
    base = {
        "x-principal-id": "admin",
        "x-roles": "knowledge_admin",
        "x-tenant-id": "t1",
    }
    base.update(extra)
    return base


async def test_admin_sources_crud_flow():
    app = create_admin_sources_app(_FakeRegistry())
    create_body = json.dumps(
        {
            "source_id": "src_1",
            "source_type": "confluence",
            "display_name": "Wiki",
            "sync_policy": "manual",
            "scope_rules": {"include": ["ENG"]},
            "authorization_basis": "2026 授权书 #1",
            "usage_scope": "内部问答",
        }
    ).encode()

    status, payload = await _call(
        app, "POST", "/admin/sources", headers=_headers(), body=create_body
    )
    assert status == 201
    assert payload["source"]["source_id"] == "src_1"

    status, payload = await _call(app, "GET", "/admin/sources", headers=_headers())
    assert status == 200
    assert [item["source_id"] for item in payload["sources"]] == ["src_1"]

    status, payload = await _call(app, "GET", "/admin/sources/src_1", headers=_headers())
    assert status == 200
    assert payload["source"]["display_name"] == "Wiki"

    status, payload = await _call(
        app,
        "PUT",
        "/admin/sources/src_1",
        headers=_headers(),
        body=json.dumps({"display_name": "Wiki 2", "status": "paused"}).encode(),
    )
    assert status == 200
    assert payload["source"]["display_name"] == "Wiki 2"
    assert payload["source"]["status"] == "paused"

    status, payload = await _call(app, "DELETE", "/admin/sources/src_1", headers=_headers())
    assert status == 200
    status, _ = await _call(app, "GET", "/admin/sources/src_1", headers=_headers())
    assert status == 404


async def test_admin_sources_auth_and_agent_restrictions():
    app = create_admin_sources_app(_FakeRegistry())
    body = json.dumps({"source_id": "s", "source_type": "upload", "display_name": "d"}).encode()

    status, _ = await _call(app, "GET", "/admin/sources")
    assert status == 401
    status, _ = await _call(app, "GET", "/admin/sources", headers={"x-principal-id": "a"})
    assert status == 400
    status, _ = await _call(
        app,
        "GET",
        "/admin/sources",
        headers=_headers(**{"x-roles": "employee"}),
    )
    assert status == 403
    status, payload = await _call(
        app,
        "POST",
        "/admin/sources",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=body,
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
    status, _ = await _call(
        app,
        "POST",
        "/admin/sources",
        headers=_headers(**{"x-roles": "system_admin"}),
        body=body,
    )
    assert status == 201
    status, _ = await _call(
        app,
        "POST",
        "/admin/sources",
        headers=_headers(),
        body=b'{"source_id": "only"}',
    )
    assert status == 400
