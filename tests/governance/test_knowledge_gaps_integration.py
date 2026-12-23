"""FR-08-08 知识盲区报告 SQL（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.knowledge_gaps import (
    PostgresKnowledgeGapRepository,
    KnowledgeGapService,
)

pytestmark = pytest.mark.integration

TENANT = "t_gaps_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'gaps') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_g1', $1, 'alice', 'web'), ('sess_g2', $1, 'bob', 'api')",
        TENANT,
    )
    now = datetime(2026, 12, 23, tzinfo=UTC)
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash,
             text_length, raw_text, created_at)
        VALUES
            ('qry_g1', $1, 'sess_g1', 'alice', 'web', 'h_gap', 5, '报销多少', $2),
            ('qry_g2', $1, 'sess_g2', 'bob', 'api', 'h_gap', 5, NULL, $2),
            ('qry_g3', $1, 'sess_g1', 'alice', 'web', 'h_ok', 5, '制度', $2)
        """,
        TENANT,
        now,
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, refused, refusal_reason,
             model_name, model_version, latency_ms, created_at)
        VALUES
            ('ans_g1', $1, 'qry_g1', '拒答', true, 'no_evidence', 'm', 'v1', 10, $2),
            ('ans_g2', $1, 'qry_g2', '拒答', true, 'no_evidence', 'm', 'v1', 10, $2),
            ('ans_g3', $1, 'qry_g3', '答案', false, NULL, 'm', 'v1', 10, $2)
        """,
        TENANT,
        now,
    )


def test_knowledge_gap_report_groups_refused_questions():
    _cleanup()
    _seed()
    try:
        service = KnowledgeGapService(PostgresKnowledgeGapRepository())
        report = asyncio.run(service.report(TENANT, min_count=2))
        assert len(report.gaps) == 1
        gap = report.gaps[0]
        assert gap.text_hash == "h_gap"
        assert gap.sample_question == "报销多少"
        assert gap.question_count == 2
        assert gap.distinct_users == 2
        assert gap.top_refusal_reason == "no_evidence"
        assert gap.channels == ("api", "web")

        assert asyncio.run(service.report(TENANT, min_count=3)).gaps == ()
    finally:
        _cleanup()
