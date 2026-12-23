"""FR-15 可观测性 Postgres 指标采集（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.observability import (
    ObservabilityService,
    PostgresObservabilityRepository,
)

pytestmark = pytest.mark.integration

TENANT = "t_obs_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM feedback WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM suppression_list WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM audit_log WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'obs') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    now = datetime.now(UTC)
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_obs', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash, text_length)
        VALUES ('qry_obs', $1, 'sess_obs', 'alice', 'web', 'h', 1)
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, refused, model_name, model_version,
             latency_ms, ttft_ms, created_at)
        VALUES
            ('ans_obs_1', $1, 'qry_obs', '答案', false, 'm', 'v1', 100, 20, $2),
            ('ans_obs_2', $1, 'qry_obs', '拒答', true, 'm', 'v1', 300, NULL, $2)
        """,
        TENANT,
        now,
    )
    db.execute(
        """
        INSERT INTO citations
            (citation_id, tenant_id, answer_id, sentence_index, chunk_content_hash,
             chunk_version, doc_version)
        VALUES ('cit_obs', $1, 'ans_obs_1', 0, 'h', '1', '1')
        """,
        TENANT,
    )
    db.execute(
        "INSERT INTO feedback (feedback_id, tenant_id, answer_id, principal_id, rating) "
        "VALUES ('fb_obs', $1, 'ans_obs_1', 'bob', -1)",
        TENANT,
    )
    db.execute(
        "INSERT INTO suppression_list "
        "(suppression_id, tenant_id, scope_type, scope_key, reason) "
        "VALUES ('sup_obs', $1, 'document', 'k', 'erasure')",
        TENANT,
    )


def test_observability_postgres_metrics():
    _cleanup()
    _seed()
    try:
        service = ObservabilityService(
            PostgresObservabilityRepository(),
            clock=lambda: datetime.now(UTC),
        )
        text = asyncio.run(service.prometheus(TENANT, window_minutes=60))
        assert 'kb_answers_total{tenant="t_obs_it"} 2' in text
        assert 'kb_refusals_total{tenant="t_obs_it"} 1' in text
        assert 'kb_refusal_rate{tenant="t_obs_it"} 0.5' in text
        assert 'kb_citation_coverage_ratio{tenant="t_obs_it"} 0.5' in text
        assert 'kb_feedback_downvotes_total{tenant="t_obs_it"} 1' in text
        assert 'kb_suppression_list_entries{tenant="t_obs_it"} 1' in text
        assert 'kb_answer_latency_ms_avg{tenant="t_obs_it"} 200.0' in text
    finally:
        _cleanup()
