"""管理面 trace 查询与删除链路可观测 API（FR-15-02/04）。"""

from __future__ import annotations

import json

from kb.api.admin_deletion import create_admin_deletion_app
from kb.api.admin_traces import create_admin_traces_app
from kb.governance.deletion_observability import (
    DeletionObservabilityReport,
    DeletionObservabilityService,
    LocationMetric,
)
from kb.governance.tracing import (
    InMemoryTraceStore,
    QueryTrace,
    QueryTracer,
    TraceQueryService,
)
from datetime import UTC, datetime


class _DeletionRepo:
    async def load(self, tenant_id: str, *, window_minutes: int):  # noqa: ANN201
        del tenant_id, window_minutes
        return DeletionObservabilityReport(
            locations=(
                LocationMetric(
                    location_type="vector", total=2, success=1, failed=1, pending=0,
                    skipped=0, avg_transition_ms=12.5, last_error="timeout",
                ),
            ),
            recent_requests=({"request_id": "req_1", "state": "CLOSED"},),
            restriction_holds_active=1,
            suppression_entries=3,
            suppression_hits=2,
            open_requests=0,
        )


async def _call(app, method, path, *, headers=None, query=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query,
        "headers": [
            (key.encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload)


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "security_auditor", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_traces_get_json_and_otlp():
    store = InMemoryTraceStore()
    tracer = QueryTracer(store=store, clock=lambda: datetime(2026, 12, 23, tzinfo=UTC))
    trace = tracer.start(
        tenant_id="t1", query_id="qry_1", channel="web",
        principal_id="alice", actor_id=None,
    )
    trace.add_span("rewrite", 1.0)
    await tracer.finish(trace, outcome="answered", source="retrieval", refusal_reason=None,
                        citation_count=1, evidence_count=1)
    app = create_admin_traces_app(TraceQueryService(store))

    status, payload = await _call(
        app, "GET", f"/admin/traces/{trace.trace_id}", headers=_headers()
    )
    assert status == 200
    assert payload["trace"]["trace_id"] == trace.trace_id

    status, payload = await _call(
        app, "GET", f"/admin/traces/{trace.trace_id}", headers=_headers(),
        query=b"format=otlp",
    )
    assert status == 200
    assert "resourceSpans" in payload

    status, _ = await _call(app, "GET", "/admin/traces/trc_missing", headers=_headers())
    assert status == 404
    status, _ = await _call(app, "GET", "/admin/traces/trc_missing")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/traces/trc_missing", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403


async def test_admin_deletion_observability_endpoint():
    app = create_admin_deletion_app(DeletionObservabilityService(_DeletionRepo()))
    status, payload = await _call(
        app, "GET", "/admin/deletion/observability", headers=_headers(),
        query=b"window_minutes=120",
    )
    assert status == 200
    assert payload["locations"][0]["location_type"] == "vector"
    assert payload["locations"][0]["failed"] == 1
    assert payload["suppression_hits"] == 2
    assert payload["restriction_holds_active"] == 1

    status, _ = await _call(
        app, "GET", "/admin/deletion/observability", headers=_headers(),
        query=b"window_minutes=0",
    )
    assert status == 400
    status, _ = await _call(app, "GET", "/admin/deletion/observability")
    assert status == 401
