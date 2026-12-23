"""FR-07-09 会话导出 Postgres 集成（需要数据库）。"""

from __future__ import annotations

import asyncio

import pytest

from kb.api.session_export import (
    PermissionDenied,
    PostgresSessionExportRepository,
    SessionExportService,
    SessionNotFound,
)
from kb.database import Database

pytestmark = pytest.mark.integration

TENANT = "t_export_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'export') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_exp', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        "INSERT INTO queries (query_id, tenant_id, session_id, principal_id, channel, "
        "text_hash, text_length, raw_text) VALUES "
        "('qry_exp', $1, 'sess_exp', 'alice', 'web', 'h', 4, '年假怎么请')",
        TENANT,
    )
    db.execute(
        "INSERT INTO answers (answer_id, tenant_id, query_id, text, model_name, "
        "model_version, latency_ms) VALUES ('ans_exp', $1, 'qry_exp', 'OA 申请', 'm', 'v1', 10)",
        TENANT,
    )
    db.execute(
        "INSERT INTO citations (citation_id, tenant_id, answer_id, sentence_index, doc_id, "
        "chunk_content_hash, chunk_version, doc_version) "
        "VALUES ('cit_exp', $1, 'ans_exp', 0, 'doc_exp', 'h', '1', '1')",
        TENANT,
    )


def test_session_export_postgres_markdown_html_and_permissions():
    _cleanup()
    _seed()
    try:
        service = SessionExportService(PostgresSessionExportRepository())
        ctype, markdown = asyncio.run(service.export(TENANT, "sess_exp", "alice"))
        assert ctype.startswith("text/markdown")
        assert "年假怎么请" in markdown and "OA 申请" in markdown and "doc_exp" in markdown

        ctype, html = asyncio.run(
            service.export(TENANT, "sess_exp", "alice", fmt="html")
        )
        assert ctype.startswith("text/html") and "<html" in html.lower()

        with pytest.raises(PermissionDenied):
            asyncio.run(service.export(TENANT, "sess_exp", "bob"))
        with pytest.raises(SessionNotFound):
            asyncio.run(service.export(TENANT, "sess_missing", "alice"))
    finally:
        _cleanup()
