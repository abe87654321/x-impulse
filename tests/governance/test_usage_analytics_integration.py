"""FR-08-10 用量分析 SQL 聚合（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.usage_analytics import (
    PostgresUsageAnalyticsRepository,
    UsageAnalyticsService,
)

pytestmark = pytest.mark.integration

TENANT = "t_usage_it"
SOURCE = "src_usage_it"
DOC = "doc_usage_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM feedback WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM documents WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sources WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute("INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'usage')", TENANT)
    db.execute(
        "INSERT INTO sources (source_id, tenant_id, source_type, display_name) "
        "VALUES ($1, $2, 'upload', 'usage')",
        SOURCE,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO documents
            (doc_id, tenant_id, source_id, external_id, title, department,
             content_hash, parser_version)
        VALUES ($1, $2, $3, 'ext-1', '制度', 'eng', 'h', 'text-v1')
        """,
        DOC,
        TENANT,
        SOURCE,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_u1', $1, 'alice', 'web'), ('sess_u2', $1, 'bob', 'api')",
        TENANT,
    )
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash,
             text_length, intent_class, created_at)
        VALUES
            ('qry_u1', $1, 'sess_u1', 'alice', 'web', 'h1', 5, 'policy', $2),
            ('qry_u2', $1, 'sess_u2', 'bob', 'api', 'h2', 5, 'other', $2)
        """,
        TENANT,
        datetime(2026, 1, 2, tzinfo=UTC),
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, refused, model_name, model_version,
             latency_ms, created_at)
        VALUES
            ('ans_u1', $1, 'qry_u1', '答案', false, 'm', 'v1', 100, $2),
            ('ans_u2', $1, 'qry_u2', '无法回答', true, 'm', 'v1', 50, $2)
        """,
        TENANT,
        datetime(2026, 1, 2, tzinfo=UTC),
    )
    db.execute(
        """
        INSERT INTO citations
            (citation_id, tenant_id, answer_id, sentence_index, doc_id,
             chunk_content_hash, chunk_version, doc_version)
        VALUES ('cit_u1', $1, 'ans_u1', 0, $2, 'ch', '1', '1')
        """,
        TENANT,
        DOC,
    )
    db.execute(
        """
        INSERT INTO feedback
            (feedback_id, tenant_id, answer_id, principal_id, rating, status,
             assigned_to, updated_at)
        VALUES ('fb_u1', $1, 'ans_u1', 'carol', -1, 'assigned', 'expert_1', now())
        """,
        TENANT,
    )


def test_usage_analytics_aggregates_by_department_and_summary():
    _cleanup()
    _seed()
    try:
        service = UsageAnalyticsService(PostgresUsageAnalyticsRepository())
        report = asyncio.run(
            service.overview(
                TENANT,
                start=datetime(2026, 1, 1, tzinfo=UTC),
                end=datetime(2026, 1, 3, tzinfo=UTC),
                group_by="department",
            )
        )
        assert report.summary.questions == 2
        assert report.summary.active_users == 2
        assert report.summary.answered == 1
        assert report.summary.refused == 1
        assert report.summary.resolved_rate == 0.5
        assert report.summary.downvotes == 1
        assert report.summary.expert_consultations == 1
        assert report.summary.avg_latency_ms == pytest.approx(75.0)
        rows = {row.key: row.metrics for row in report.rows}
        assert rows["eng"].questions == 1
        assert rows["eng"].downvotes == 1
        assert rows["unknown"].refused == 1

        by_department = asyncio.run(
            service.overview(TENANT, group_by="scenario", department="eng")
        )
        assert by_department.summary.questions == 1
        assert [row.key for row in by_department.rows] == ["web"]

        by_day = asyncio.run(service.overview(TENANT, group_by="day"))
        assert [row.key for row in by_day.rows] == ["2026-01-02"]
    finally:
        _cleanup()
