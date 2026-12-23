"""结构化日志 schema 与全链路追踪 —— FR-15-01 / FR-15-02。

- 固定结构化日志必含字段（trace_id / tenant / principal / actor / query_id /
  channel / 分阶段耗时 / outcome 等），缺失即报错；
- 每次提问生成 QueryTrace，记录 rewrite / retrieve_generate / policy / persist
  等阶段 span，持久化到 `query_traces`，并支持导出 OpenTelemetry 风格 OTLP JSON。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Mapping
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env

REQUIRED_LOG_FIELDS = (
    "trace_id",
    "tenant_id",
    "principal_id",
    "actor_id",
    "query_id",
    "channel",
    "durations_ms",
    "outcome",
    "refusal_reason",
    "source",
    "citation_count",
    "evidence_count",
)


_CURRENT_TRACE: ContextVar[QueryTrace | None] = ContextVar(
    "kb_query_trace", default=None
)


def set_current_trace(trace: QueryTrace | None) -> Token[QueryTrace | None]:
    return _CURRENT_TRACE.set(trace)


def reset_current_trace(token: Token[QueryTrace | None]) -> None:
    _CURRENT_TRACE.reset(token)


def add_current_span(
    name: str, duration_ms: float, attributes: Mapping[str, object] | None = None
) -> None:
    trace = _CURRENT_TRACE.get()
    if trace is not None:
        trace.add_span(name, duration_ms, attributes)


class StructuredLogError(ValueError):
    """结构化日志缺少必含字段。"""


class TraceNotFound(LookupError):
    """trace 不存在。"""


@dataclass
class Span:
    name: str
    duration_ms: float
    attributes: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "duration_ms": round(self.duration_ms, 3),
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Span:
        attrs = data.get("attributes")
        return cls(
            name=str(data.get("name", "")),
            duration_ms=float(str(data.get("duration_ms", 0.0) or 0.0)),
            attributes=dict(attrs) if isinstance(attrs, Mapping) else {},
        )


@dataclass
class QueryTrace:
    trace_id: str
    tenant_id: str
    query_id: str
    channel: str
    principal_id: str | None
    actor_id: str | None
    started_at: datetime
    completed_at: datetime | None = None
    spans: list[Span] = field(default_factory=list)
    outcome: str = "in_progress"
    refusal_reason: str | None = None
    source: str = "retrieval"
    citation_count: int = 0
    evidence_count: int = 0

    def add_span(
        self, name: str, duration_ms: float, attributes: Mapping[str, object] | None = None
    ) -> None:
        self.spans.append(
            Span(
                name=name,
                duration_ms=max(0.0, float(duration_ms)),
                attributes=dict(attributes or {}),
            )
        )

    def finish(
        self,
        *,
        outcome: str,
        refusal_reason: str | None,
        source: str,
        citation_count: int,
        evidence_count: int,
        completed_at: datetime | None = None,
    ) -> None:
        self.outcome = outcome
        self.refusal_reason = refusal_reason
        self.source = source
        self.citation_count = citation_count
        self.evidence_count = evidence_count
        self.completed_at = completed_at or datetime.now(UTC)

    def durations_ms(self) -> dict[str, float]:
        durations: dict[str, float] = {}
        for span in self.spans:
            durations[span.name] = round(
                durations.get(span.name, 0.0) + round(span.duration_ms, 3), 3
            )
        return durations

    def to_dict(self) -> dict[str, object]:
        return {
            "trace_id": self.trace_id,
            "tenant_id": self.tenant_id,
            "query_id": self.query_id,
            "channel": self.channel,
            "principal_id": self.principal_id,
            "actor_id": self.actor_id,
            "started_at": self.started_at.isoformat(),
            "completed_at": (
                None if self.completed_at is None else self.completed_at.isoformat()
            ),
            "spans": [span.to_dict() for span in self.spans],
            "durations_ms": self.durations_ms(),
            "outcome": self.outcome,
            "refusal_reason": self.refusal_reason,
            "source": self.source,
            "citation_count": self.citation_count,
            "evidence_count": self.evidence_count,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> QueryTrace:
        spans_raw = data.get("spans")
        spans = [
            Span.from_dict(item)
            for item in (spans_raw if isinstance(spans_raw, list) else [])
            if isinstance(item, Mapping)
        ]
        return cls(
            trace_id=str(data["trace_id"]),
            tenant_id=str(data["tenant_id"]),
            query_id=str(data["query_id"]),
            channel=str(data.get("channel", "")),
            principal_id=_opt_str(data.get("principal_id")),
            actor_id=_opt_str(data.get("actor_id")),
            started_at=_parse_dt(data.get("started_at")),
            completed_at=_parse_dt(data.get("completed_at")),
            spans=spans,
            outcome=str(data.get("outcome", "unknown")),
            refusal_reason=_opt_str(data.get("refusal_reason")),
            source=str(data.get("source", "retrieval")),
            citation_count=int(str(data.get("citation_count", 0) or 0)),
            evidence_count=int(str(data.get("evidence_count", 0) or 0)),
        )

    def to_otlp(self) -> dict[str, object]:
        trace_hex = hashlib.sha256(self.trace_id.encode("utf-8")).hexdigest()[:32]
        base_ns = self.started_at.timestamp() * 1_000_000_000
        offset_ms = 0.0
        otlp_spans: list[dict[str, object]] = []
        for index, span in enumerate(self.spans):
            start_ns = int(base_ns + offset_ms * 1_000_000)
            end_ns = int(start_ns + span.duration_ms * 1_000_000)
            offset_ms += span.duration_ms
            span_hex = hashlib.sha256(
                f"{self.trace_id}:{index}:{span.name}".encode()
            ).hexdigest()[:16]
            otlp_spans.append(
                {
                    "traceId": trace_hex,
                    "spanId": span_hex,
                    "name": span.name,
                    "kind": 1,
                    "startTimeUnixNano": str(start_ns),
                    "endTimeUnixNano": str(end_ns),
                    "attributes": _otlp_attributes(span.attributes),
                }
            )
        return {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "kb-rag"}},
                            {"key": "tenant_id", "value": {"stringValue": self.tenant_id}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "kb.query", "version": "1.0"},
                            "spans": otlp_spans,
                        }
                    ],
                }
            ]
        }


def _otlp_attributes(attrs: Mapping[str, object]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for key, value in attrs.items():
        if isinstance(value, bool):
            encoded: dict[str, object] = {"boolValue": value}
        elif isinstance(value, int):
            encoded = {"intValue": str(value)}
        elif isinstance(value, float):
            encoded = {"doubleValue": value}
        else:
            encoded = {"stringValue": str(value)}
        result.append({"key": key, "value": encoded})
    return result


def _opt_str(value: object) -> str | None:
    return None if value is None else str(value)


def _parse_dt(value: object) -> datetime:
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed
    return datetime.now(UTC)


class TraceStore(Protocol):
    async def save(self, trace: QueryTrace) -> None: ...

    async def get(self, tenant_id: str, trace_id: str) -> QueryTrace | None: ...


class InMemoryTraceStore:
    def __init__(self) -> None:
        self._traces: dict[tuple[str, str], QueryTrace] = {}

    async def save(self, trace: QueryTrace) -> None:
        self._traces[(trace.tenant_id, trace.trace_id)] = trace

    async def get(self, tenant_id: str, trace_id: str) -> QueryTrace | None:
        return self._traces.get((tenant_id, trace_id))


_INSERT_SQL = """
INSERT INTO query_traces (trace_id, tenant_id, query_id, payload, created_at)
VALUES ($1, $2, $3, $4::jsonb, $5)
ON CONFLICT (trace_id) DO UPDATE SET payload = EXCLUDED.payload
"""
_GET_SQL = """
SELECT payload FROM query_traces WHERE tenant_id = $1 AND trace_id = $2
"""


class PostgresTraceStore:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def save(self, trace: QueryTrace) -> None:
        conn = await asyncpg.connect(self._dsn)
        try:
            await conn.execute(
                _INSERT_SQL,
                trace.trace_id,
                trace.tenant_id,
                trace.query_id,
                json.dumps(trace.to_dict(), ensure_ascii=False),
                trace.started_at,
            )
        finally:
            await conn.close()

    async def get(self, tenant_id: str, trace_id: str) -> QueryTrace | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, trace_id)
        finally:
            await conn.close()
        if row is None:
            return None
        raw = row["payload"]
        payload = json.loads(raw) if isinstance(raw, str) else raw
        return QueryTrace.from_dict(payload)


@dataclass(frozen=True)
class StructuredLogEvent:
    trace_id: str
    tenant_id: str
    principal_id: str | None
    actor_id: str | None
    query_id: str
    channel: str
    durations_ms: dict[str, float]
    outcome: str
    refusal_reason: str | None
    source: str
    citation_count: int
    evidence_count: int

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "trace_id": self.trace_id,
            "tenant_id": self.tenant_id,
            "principal_id": self.principal_id,
            "actor_id": self.actor_id,
            "query_id": self.query_id,
            "channel": self.channel,
            "durations_ms": dict(self.durations_ms),
            "outcome": self.outcome,
            "refusal_reason": self.refusal_reason,
            "source": self.source,
            "citation_count": self.citation_count,
            "evidence_count": self.evidence_count,
        }
        missing = [field for field in REQUIRED_LOG_FIELDS if field not in payload]
        if missing:
            raise StructuredLogError(f"结构化日志缺少字段：{missing}")
        return payload

    @classmethod
    def from_trace(cls, trace: QueryTrace) -> StructuredLogEvent:
        return cls(
            trace_id=trace.trace_id,
            tenant_id=trace.tenant_id,
            principal_id=trace.principal_id,
            actor_id=trace.actor_id,
            query_id=trace.query_id,
            channel=trace.channel,
            durations_ms=trace.durations_ms(),
            outcome=trace.outcome,
            refusal_reason=trace.refusal_reason,
            source=trace.source,
            citation_count=trace.citation_count,
            evidence_count=trace.evidence_count,
        )


class StructuredLogLogger:
    def __init__(self, logger_name: str = "kb.query") -> None:
        self._logger = logging.getLogger(logger_name)

    def emit(self, event: StructuredLogEvent) -> None:
        payload = event.to_dict()
        self._logger.info(json.dumps(payload, ensure_ascii=False, sort_keys=True))


class QueryTracer:
    def __init__(
        self,
        *,
        store: TraceStore | None = None,
        logger: StructuredLogLogger | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._logger = logger
        self._clock = clock or (lambda: datetime.now(UTC))

    def start(
        self,
        *,
        tenant_id: str,
        query_id: str,
        channel: str,
        principal_id: str | None,
        actor_id: str | None,
    ) -> QueryTrace:
        return QueryTrace(
            trace_id=f"trc_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            query_id=query_id,
            channel=channel,
            principal_id=principal_id,
            actor_id=actor_id,
            started_at=self._clock(),
        )

    async def finish(
        self,
        trace: QueryTrace,
        *,
        outcome: str,
        refusal_reason: str | None,
        source: str,
        citation_count: int,
        evidence_count: int,
    ) -> None:
        trace.finish(
            outcome=outcome,
            refusal_reason=refusal_reason,
            source=source,
            citation_count=citation_count,
            evidence_count=evidence_count,
            completed_at=self._clock(),
        )
        if self._store is not None:
            await self._store.save(trace)
        if self._logger is not None:
            self._logger.emit(StructuredLogEvent.from_trace(trace))


class TraceQueryService:
    def __init__(self, store: TraceStore) -> None:
        self._store = store

    async def get(
        self, tenant_id: str, trace_id: str, *, format: str = "json"
    ) -> dict[str, object]:
        trace = await self._store.get(tenant_id, trace_id)
        if trace is None:
            raise TraceNotFound(trace_id)
        if format == "otlp":
            return trace.to_otlp()
        if format != "json":
            raise ValueError("format 只支持 json 或 otlp")
        return trace.to_dict()


__all__ = [
    "REQUIRED_LOG_FIELDS",
    "add_current_span",
    "reset_current_trace",
    "set_current_trace",
    "InMemoryTraceStore",
    "PostgresTraceStore",
    "QueryTrace",
    "QueryTracer",
    "Span",
    "StructuredLogError",
    "StructuredLogEvent",
    "StructuredLogLogger",
    "TraceNotFound",
    "TraceQueryService",
    "TraceStore",
]
