"""FR-14-07 答案下架 Postgres 持久化（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.human_intervention import (
    HumanInterventionService,
    InterventionNotFound,
    PostgresTakedownRepository,
)
from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
from kb.governance.settings_store import InMemorySettingsStore

pytestmark = pytest.mark.integration

TENANT = "t_intervention_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM answer_takedowns WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'intervention') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_int', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash, text_length)
        VALUES ('qry_int', $1, 'sess_int', 'alice', 'web', 'h', 1)
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, model_name, model_version, latency_ms)
        VALUES ('ans_int', $1, 'qry_int', '答案', 'm', 'v1', 10)
        """,
        TENANT,
    )


def test_answer_takedown_postgres_flow():
    _cleanup()
    _seed()
    try:
        service = HumanInterventionService(
            PostgresTakedownRepository(),
            settings=InMemorySettingsStore(),
            clock=lambda: datetime.now(UTC),
        )
        record = asyncio.run(
            service.takedown_answer(
                TENANT, "ans_int", "内容过期", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
            )
        )
        assert record.answer_id == "ans_int"
        assert len(asyncio.run(service.list_takedowns(TENANT))) == 1
        again = asyncio.run(
            service.takedown_answer(
                TENANT, "ans_int", "重复", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
            )
        )
        assert again.reason == "内容过期"
        with pytest.raises(InterventionNotFound):
            asyncio.run(
                service.takedown_answer(
                    TENANT, "ans_missing", "x", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
                )
            )
    finally:
        _cleanup()
