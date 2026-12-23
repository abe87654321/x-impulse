"""FR-10-04 线上抽检 Postgres 流程（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.online_review import (
    OnlineSamplingService,
    PostgresOnlineReviewRepository,
)
from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
from kb.governance.settings_store import InMemorySettingsStore

pytestmark = pytest.mark.integration

TENANT = "t_review_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM online_review_samples WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'review') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_rev', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash, text_length)
        VALUES ('qry_rev', $1, 'sess_rev', 'alice', 'web', 'h', 1)
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, model_name, model_version, latency_ms)
        VALUES ('ans_rev', $1, 'qry_rev', '答案', 'm', 'v1', 10)
        """,
        TENANT,
    )


def test_online_review_postgres_flow():
    _cleanup()
    _seed()
    try:
        service = OnlineSamplingService(
            PostgresOnlineReviewRepository(),
            settings=InMemorySettingsStore(),
            clock=lambda: datetime.now(UTC),
        )
        asyncio.run(
            service.update_sample_rate(
                [ROLE_SYSTEM_ADMIN], TENANT, 1.0, updated_by="admin"
            )
        )
        sample = asyncio.run(service.maybe_sample(TENANT, "qry_rev", "ans_rev"))
        assert sample is not None
        assert asyncio.run(service.maybe_sample(TENANT, "qry_rev", "ans_rev")) is None
        reviewed = asyncio.run(
            service.review_sample(
                [ROLE_SYSTEM_ADMIN], TENANT, sample.sample_id, 5, "很好",
                reviewer_id="admin",
            )
        )
        assert reviewed.status == "reviewed"
        assert reviewed.score == 5
        pending = asyncio.run(service.list_samples([ROLE_SYSTEM_ADMIN], TENANT, status="pending"))
        assert pending == []
    finally:
        _cleanup()
