"""FR-07-08 服务端收藏与历史 Postgres 集成（需要数据库）。"""

from __future__ import annotations

import asyncio

import pytest

from kb.api.user_library import (
    PostgresUserLibraryRepository,
    UserLibraryService,
)
from kb.database import Database
from kb.governance.settings_service import ROLE_KNOWLEDGE_ADMIN, SettingsWriteDenied

pytestmark = pytest.mark.integration

TENANT = "t_library_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM user_favorites WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'library') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_lib', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        "INSERT INTO queries (query_id, tenant_id, session_id, principal_id, channel, "
        "text_hash, text_length, raw_text) VALUES "
        "('qry_lib', $1, 'sess_lib', 'alice', 'web', 'h', 4, '年假怎么请')",
        TENANT,
    )
    db.execute(
        "INSERT INTO answers (answer_id, tenant_id, query_id, text, model_name, "
        "model_version, latency_ms) VALUES ('ans_lib', $1, 'qry_lib', 'OA 申请', 'm', 'v1', 10)",
        TENANT,
    )


def test_user_library_postgres_favorites_history_and_ownership():
    _cleanup()
    _seed()
    try:
        service = UserLibraryService(PostgresUserLibraryRepository())
        favorite = asyncio.run(service.add_favorite(TENANT, "alice", "ans_lib"))
        assert favorite.answer_id == "ans_lib"
        assert favorite.answer_text == "OA 申请"
        assert len(asyncio.run(service.list_favorites(TENANT, "alice"))) == 1

        with pytest.raises(SettingsWriteDenied):
            asyncio.run(service.add_favorite(TENANT, "bob", "ans_lib"))
        allowed = asyncio.run(
            service.add_favorite(TENANT, "admin", "ans_lib", roles=[ROLE_KNOWLEDGE_ADMIN])
        )
        assert allowed.answer_id == "ans_lib"

        history = asyncio.run(service.history(TENANT, "alice"))
        assert history[0]["query_id"] == "qry_lib"
        assert history[0]["session_id"] == "sess_lib"
        assert history[0]["answer_text"] == "OA 申请"
        assert asyncio.run(service.remove_favorite(TENANT, "alice", "ans_lib")) is True
        assert asyncio.run(service.remove_favorite(TENANT, "alice", "ans_lib")) is False
        assert asyncio.run(service.list_favorites(TENANT, "alice")) == []
    finally:
        _cleanup()
