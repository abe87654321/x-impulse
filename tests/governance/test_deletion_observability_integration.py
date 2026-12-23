"""FR-15-02/04 Postgres trace 存储与删除链路可观测（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kb.database import Database
from kb.governance.deletion_observability import (
    DeletionObservabilityService,
    PostgresDeletionObservabilityRepository,
)
from kb.governance.tracing import (
    PostgresTraceStore,
    QueryTracer,
    TraceQueryService,
)

pytestmark = pytest.mark.integration

TENANT = "t_obs15_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM query_traces WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM erasure_scopes WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM erasure_requests WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM restriction_holds WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM suppression_list WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM audit_log WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def test_postgres_trace_store_and_deletion_observability():
    _cleanup()
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'obs15') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    now = datetime.now(UTC)
    try:
        tracer = QueryTracer(
            store=PostgresTraceStore(), clock=lambda: now
        )
        trace = tracer.start(
            tenant_id=TENANT, query_id="qry_15", channel="web",
            principal_id="alice", actor_id=None,
        )
        trace.add_span("rewrite", 2.0)
        trace.add_span("retrieve_generate", 20.0, {"evidence_count": 1})
        asyncio.run(
            tracer.finish(trace, outcome="answered", source="retrieval",
                          refusal_reason=None, citation_count=1, evidence_count=1)
        )
        service = TraceQueryService(PostgresTraceStore())
        data = asyncio.run(service.get(TENANT, trace.trace_id))
        assert data["trace_id"] == trace.trace_id
        assert data["durations_ms"]["retrieve_generate"] == 20.0
        otlp = asyncio.run(service.get(TENANT, trace.trace_id, format="otlp"))
        assert len(otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]) == 2

        db.execute(
            """
            INSERT INTO erasure_requests
                (request_id, tenant_id, trigger_type, state, received_at, deadline_at)
            VALUES ('req_15', $1, 'T2', 'CLOSED', $2, $3)
            """,
            TENANT, now, now + timedelta(days=15),
        )
        db.execute(
            """
            INSERT INTO erasure_scopes
                (scope_id, tenant_id, request_id, location_type, location_id, action,
                 status, attempts, logical_completed_at, physical_completed_at, last_error)
            VALUES
                ('sc_1', $1, 'req_15', 'vector', 'doc_1', 'purge', 'PHYSICAL_DONE', 1,
                 $2::timestamptz, $2::timestamptz + interval '10 milliseconds', NULL),
                ('sc_2', $1, 'req_15', 'backup', 'doc_1', 'crypto_shred', 'FAILED', 3,
                 NULL, NULL, 'timeout')
            """,
            TENANT, now,
        )
        db.execute(
            "INSERT INTO restriction_holds "
            "(hold_id, tenant_id, location_type, location_id, reason) "
            "VALUES ('hold_15', $1, 'document', 'doc_1', 'legal_hold')",
            TENANT,
        )
        db.execute(
            "INSERT INTO suppression_list "
            "(suppression_id, tenant_id, scope_type, scope_key, reason) "
            "VALUES ('sup_15', $1, 'document', 'k', 'erasure')",
            TENANT,
        )
        db.execute(
            """
            INSERT INTO audit_log (tenant_id, ts, category, action, target_type, target_id,
                                   payload, row_hash)
            VALUES ($1, $2, 'security', 'suppression_hit', 'document', 'doc_1',
                    '{}'::jsonb, 'rh15')
            """,
            TENANT, now,
        )
        report = asyncio.run(
            DeletionObservabilityService(
                PostgresDeletionObservabilityRepository(), clock=lambda: now
            ).report(TENANT, window_minutes=60)
        )
        locations = {item["location_type"]: item for item in report["locations"]}
        assert locations["vector"]["success"] == 1
        assert locations["backup"]["failed"] == 1
        assert locations["backup"]["last_error"] == "timeout"
        assert report["restriction_holds_active"] == 1
        assert report["suppression_entries"] == 1
        assert report["suppression_hits"] == 1
        assert report["recent_requests"][0]["request_id"] == "req_15"
    finally:
        _cleanup()
