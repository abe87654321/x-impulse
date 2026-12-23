"""FR-15-01/02 结构化日志 schema 与全链路 trace（含 OTLP 导出）。"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from kb.governance.tracing import (
    REQUIRED_LOG_FIELDS,
    InMemoryTraceStore,
    QueryTrace,
    QueryTracer,
    StructuredLogEvent,
    StructuredLogLogger,
    TraceNotFound,
    TraceQueryService,
)


async def test_trace_spans_roundtrip_and_otlp_shape():
    store = InMemoryTraceStore()
    tracer = QueryTracer(store=store, clock=lambda: datetime(2026, 12, 23, tzinfo=UTC))
    trace = tracer.start(
        tenant_id="t1", query_id="qry_1", channel="web",
        principal_id="alice", actor_id=None,
    )
    trace.add_span("rewrite", 2.0, {"rewritten": True})
    trace.add_span("retrieve_generate", 30.0, {"evidence_count": 2})
    await tracer.finish(
        trace, outcome="answered", source="retrieval",
        refusal_reason=None, citation_count=1, evidence_count=2,
    )
    stored = await store.get("t1", trace.trace_id)
    assert stored is not None
    assert [span.name for span in stored.spans] == ["rewrite", "retrieve_generate"]

    service = TraceQueryService(store)
    as_dict = await service.get("t1", trace.trace_id)
    assert as_dict["trace_id"] == trace.trace_id
    assert as_dict["durations_ms"]["retrieve_generate"] == 30.0
    assert as_dict["outcome"] == "answered"

    otlp = await service.get("t1", trace.trace_id, format="otlp")
    spans = otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 2
    assert spans[0]["name"] == "rewrite"
    assert {"traceId", "spanId", "startTimeUnixNano", "endTimeUnixNano"} <= set(spans[0])

    try:
        await service.get("t1", "trc_missing")
    except TraceNotFound:
        pass
    else:
        raise AssertionError("missing trace should raise")


def test_structured_log_event_required_fields_and_json(caplog):
    trace = QueryTrace(
        trace_id="trc_1", tenant_id="t1", query_id="qry_1", channel="web",
        principal_id="alice", actor_id=None,
        started_at=datetime(2026, 12, 23, tzinfo=UTC),
    )
    trace.add_span("rewrite", 1.5)
    trace.finish(
        outcome="refused", refusal_reason="forbidden_topic",
        source="forbidden_topic", citation_count=0, evidence_count=0,
    )
    event = StructuredLogEvent.from_trace(trace)
    payload = event.to_dict()
    assert set(REQUIRED_LOG_FIELDS) <= set(payload)
    for field in REQUIRED_LOG_FIELDS:
        assert field in payload
        assert field in payload and payload[field] is not None or field in {
            "actor_id", "refusal_reason", "principal_id"
        }
    with caplog.at_level(logging.INFO, logger="kb.query"):
        StructuredLogLogger().emit(event)
    line = json.loads(caplog.records[-1].message)
    assert line["trace_id"] == "trc_1"
    assert line["durations_ms"]["rewrite"] == 1.5
    assert line["outcome"] == "refused"
