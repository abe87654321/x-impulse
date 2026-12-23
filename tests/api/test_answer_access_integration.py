"""FR-07 答案与引用查询 Postgres + 分享权限（需要数据库）。"""

from __future__ import annotations

import asyncio

import pytest

from kb.api.answer_access import (
    AnswerAccessService,
    PermissionDenied,
    PostgresAnswerAccessRepository,
)
from kb.database import Database
from kb.governance.settings_service import ROLE_KNOWLEDGE_ADMIN

pytestmark = pytest.mark.integration

TENANT = "t_answer_access_it"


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
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'access') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_da', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        "INSERT INTO queries (query_id, tenant_id, session_id, principal_id, channel, "
        "text_hash, text_length) VALUES ('qry_da', $1, 'sess_da', 'alice', 'web', 'h', 1)",
        TENANT,
    )
    db.execute(
        "INSERT INTO answers (answer_id, tenant_id, query_id, text, model_name, "
        "model_version, latency_ms) VALUES ('ans_da', $1, 'qry_da', '回答', 'm', 'v1', 10)",
        TENANT,
    )
    db.execute(
        "INSERT INTO citations (citation_id, tenant_id, answer_id, sentence_index, doc_id, "
        "chunk_content_hash, chunk_version, doc_version) "
        "VALUES ('cit_da', $1, 'ans_da', 0, 'doc_da', 'h', '1', '1')",
        TENANT,
    )


def test_answer_access_owner_and_admin_permissions():
    _cleanup()
    _seed()
    try:
        service = AnswerAccessService(PostgresAnswerAccessRepository())
        data = asyncio.run(service.get(TENANT, "ans_da", "alice"))
        assert data["answer"]["text"] == "回答"
        assert data["citations"][0]["doc_id"] == "doc_da"

        with pytest.raises(PermissionDenied):
            asyncio.run(service.get(TENANT, "ans_da", "bob"))
        admin_data = asyncio.run(
            service.get(TENANT, "ans_da", "admin", roles=[ROLE_KNOWLEDGE_ADMIN])
        )
        assert admin_data["answer"]["answer_id"] == "ans_da"
    finally:
        _cleanup()
