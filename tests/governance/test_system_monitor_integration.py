"""FR-08-12 系统监控 SQL（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kb.database import Database
from kb.governance.system_monitor import PostgresSystemMonitorRepository

pytestmark = pytest.mark.integration

TENANT = "t_monitor_it"
SOURCE = "src_monitor_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sync_runs WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sources WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute("INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'mon')", TENANT)
    db.execute(
        "INSERT INTO sources (source_id, tenant_id, source_type, display_name, status) "
        "VALUES ($1, $2, 'upload', 'mon', 'error')",
        SOURCE,
        TENANT,
    )
    now = datetime.now(UTC)
    db.execute(
        """
        INSERT INTO sync_runs (run_id, tenant_id, source_id, mode, status, started_at)
        VALUES ('run_m1', $1, $2, 'full', 'failed', $3),
               ('run_m2', $1, $2, 'full', 'running', $3)
        """,
        TENANT,
        SOURCE,
        now,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_m1', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash, text_length)
        VALUES ('qry_m1', $1, 'sess_m1', 'alice', 'web', 'h', 1)
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, model_name, model_version,
             latency_ms, ttft_ms)
        VALUES
            ('ans_m1', $1, 'qry_m1', 'a', 'm', 'v1', 100, 30),
            ('ans_m2', $1, 'qry_m1', 'b', 'm', 'v1', 300, NULL)
        """,
        TENANT,
    )


def test_postgres_monitor_repository_stats():
    _cleanup()
    _seed()
    try:
        repo = PostgresSystemMonitorRepository()
        assert asyncio.run(repo.ping()) is True
        since = datetime.now(UTC) - timedelta(hours=1)
        queues = asyncio.run(repo.queue_stats(TENANT, since))
        assert queues.running_syncs == 1
        assert queues.failed_syncs == 1
        assert queues.error_sources == 1
        latency = asyncio.run(repo.latency_stats(TENANT, since))
        assert latency.samples == 2
        assert latency.avg_latency_ms == pytest.approx(200.0)
        assert latency.p95_latency_ms == pytest.approx(290.0)
        assert latency.avg_ttft_ms == pytest.approx(30.0)
    finally:
        _cleanup()
