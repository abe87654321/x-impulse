"""FR-14-09 答案可解释回放 Postgres（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from kb.database import Database
from kb.governance.answer_explain import (
    AnswerExplainService,
    AnswerNotFoundError,
    PostgresAnswerExplainRepository,
)

pytestmark = pytest.mark.integration

TENANT = "t_explain_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM audit_log WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM citations WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM answers WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM queries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sessions WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'explain') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    now = datetime.now(UTC)
    db.execute(
        "INSERT INTO sessions (session_id, tenant_id, principal_id, channel) "
        "VALUES ('sess_exp', $1, 'alice', 'web')",
        TENANT,
    )
    db.execute(
        """
        INSERT INTO queries
            (query_id, tenant_id, session_id, principal_id, channel, text_hash,
             text_length, intent_class)
        VALUES ('qry_exp', $1, 'sess_exp', 'alice', 'web', 'h_exp', 4, 'policy')
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO answers
            (answer_id, tenant_id, query_id, text, refused, model_name, model_version,
             latency_ms, ttft_ms, created_at)
        VALUES ('ans_exp', $1, 'qry_exp', '答案。', false, 'm', 'v1', 120, 30, $2)
        """,
        TENANT,
        now,
    )
    db.execute(
        """
        INSERT INTO citations
            (citation_id, tenant_id, answer_id, sentence_index, chunk_id, doc_id,
             page_no, char_start, char_end, chunk_content_hash, chunk_version, doc_version)
        VALUES ('cit_exp', $1, 'ans_exp', 0, NULL, 'doc_exp', 1, 0, 3, 'h', '1', '1')
        """,
        TENANT,
    )
    db.execute(
        """
        INSERT INTO audit_log
            (tenant_id, ts, category, action, target_type, target_id, payload, row_hash)
        VALUES ($1, $2, 'answer', 'answered', 'answer', 'ans_exp',
                '{"query_id":"qry_exp","refused":false}'::jsonb, 'rh1')
        """,
        TENANT,
        now,
    )


def test_postgres_answer_explain_replays_chain():
    _cleanup()
    _seed()
    try:
        service = AnswerExplainService(PostgresAnswerExplainRepository())
        explanation = asyncio.run(service.explain(TENANT, "ans_exp"))
        assert explanation.query_id == "qry_exp"
        assert explanation.answer["text"] == "答案。"
        assert explanation.query["raw_text"] is None
        assert explanation.query["intent_class"] == "policy"
        assert len(explanation.citations) == 1
        assert explanation.citations[0]["chunk_content_hash"] == "h"
        assert explanation.audit_events
        with pytest.raises(AnswerNotFoundError):
            asyncio.run(service.explain(TENANT, "ans_missing"))
    finally:
        _cleanup()
