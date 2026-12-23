"""FR-15-06 运营视角看板 Postgres 集成（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.operations_dashboard import (
    OperationsDashboardService,
    PostgresOperationsDashboardRepository,
)

pytestmark = pytest.mark.integration

TENANT = "t_ops_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM feedback WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'ops') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    now = datetime.now(UTC)
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_ops', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        "INSERT INTO queries (query_id, tenant_id, session_id, principal_id, channel, "
        "text_hash, text_length, raw_text, created_at) VALUES "
        "('qry_ops1', $1, 'sess_ops', 'alice', 'web', 'h_gap', 4, '报销多少', $2), "
        "('qry_ops2', $1, 'sess_ops', 'alice', 'web', 'h_gap', 4, NULL, $2)",
        TENANT,
        now,
    )
    db.execute(
        "INSERT INTO answers (answer_id, tenant_id, query_id, text, refused, "
        "refusal_reason, confidence, model_name, model_version, latency_ms, created_at) "
        "VALUES "
        "('ans_ops1', $1, 'qry_ops1', '', true, 'no_evidence', NULL, 'm', 'v1', 10, $2), "
        "('ans_ops2', $1, 'qry_ops2', '', true, 'no_evidence', 0.2, 'm', 'v1', 10, $2)",
        TENANT,
        now,
    )
    db.execute(
        "INSERT INTO feedback (feedback_id, tenant_id, answer_id, principal_id, rating) "
        "VALUES ('fb_ops', $1, 'ans_ops2', 'bob', -1)",
        TENANT,
    )


def test_operations_dashboard_postgres_rates_and_top_failures():
    _cleanup()
    _seed()
    try:
        service = OperationsDashboardService(
            PostgresOperationsDashboardRepository(),
            clock=lambda: datetime.now(UTC),
        )
        report = asyncio.run(service.report(TENANT, window_minutes=60, top_n=5))
        metrics = report["metrics"]
        assert metrics["answers"] == 2
        assert metrics["empty_answer_rate"] == 1.0
        assert metrics["low_confidence_ratio"] == 1.0
        assert metrics["downvote_rate"] == 0.5
        failures = report["retrieval_failures"]
        assert failures[0]["text_hash"] == "h_gap"
        assert failures[0]["question_count"] == 2
        assert failures[0]["top_refusal_reason"] == "no_evidence"
    finally:
        _cleanup()
