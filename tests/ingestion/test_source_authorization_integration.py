"""FR-14-05 知识来源授权依据 Postgres 流程（需要数据库）。"""

from __future__ import annotations

import asyncio
import json

import pytest

from kb.database import Database
from kb.indexing.pipeline import IndexingPipeline
from kb.indexing.store import PostgresDocumentStore
from kb.ingestion.source_authorization import (
    PostgresSourceAuthorizationChecker,
    SourceUnauthorizedError,
)
from kb.ingestion.source_registry import PostgresSourceRegistry
from tests.indexing.fakes import FakeConnector, FakeDoc

pytestmark = pytest.mark.integration

TENANT = "t_auth_it"
SOURCE = "src_auth_it"


async def _call(app, method, path, *, headers=None, body=b""):  # noqa: ANN001, ANN201
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": b"",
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


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM chunk_vectors WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM chunks WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM acl_entries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM documents WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sources WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def test_source_registry_records_authorization_and_pipeline_blocks_until_set():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'auth') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    try:
        registry = PostgresSourceRegistry()
        record = asyncio.run(
            registry.create(TENANT, source_id=SOURCE, source_type="upload", display_name="src")
        )
        assert record.authorization_basis is None
        checker = PostgresSourceAuthorizationChecker()
        assert asyncio.run(checker.is_authorized(TENANT, SOURCE)) is False

        connector = FakeConnector([FakeDoc("ext-1", "需授权的文档内容。")])
        store = PostgresDocumentStore()
        pipeline = IndexingPipeline(
            connector,
            store,
            tenant_id=TENANT,
            source_id=SOURCE,
            authorization=checker,
        )
        with pytest.raises(SourceUnauthorizedError):
            asyncio.run(pipeline.run())
        assert Database().fetch(
            "SELECT doc_id FROM documents WHERE tenant_id = $1", TENANT
        ) == []

        updated = asyncio.run(
            registry.update(
                TENANT,
                SOURCE,
                authorization_basis="2026-年度内容授权书 #A-1",
                usage_scope="仅限内部知识问答",
            )
        )
        assert updated.authorization_basis == "2026-年度内容授权书 #A-1"
        assert updated.usage_scope == "仅限内部知识问答"
        assert asyncio.run(checker.is_authorized(TENANT, SOURCE)) is True
        stats = asyncio.run(pipeline.run())
        assert stats.indexed == 1
    finally:
        _cleanup()
