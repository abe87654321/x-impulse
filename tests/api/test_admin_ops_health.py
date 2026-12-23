"""管理面运营看板 / SLO / 向量库健康 API（FR-15-06/07/08）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from kb.api.admin_operations import create_admin_operations_app
from kb.api.admin_slo import create_admin_slo_app
from kb.api.admin_vector_health import create_admin_vector_health_app
from kb.governance.observability import OperationalMetrics
from kb.governance.operations_dashboard import OperationsDashboardService
from kb.governance.settings_store import InMemorySettingsStore
from kb.governance.slo import SloService
from kb.governance.vector_health import VectorHealth, VectorHealthService


class _DashRepo:
    async def load(self, tenant_id, *, since, top_n, low_confidence_threshold):  # noqa: ANN001, ANN201
        del tenant_id, since, top_n, low_confidence_threshold
        return {
            "answers": 4, "empty_answers": 1, "confidence_samples": 2,
            "low_confidence_answers": 1, "downvoted_answers": 1,
            "retrieval_failures": [],
        }


class _MetricsRepo:
    async def collect(self, tenant_id, *, window_minutes):  # noqa: ANN001, ANN201
        del tenant_id, window_minutes
        return OperationalMetrics(
            questions=10, answers=10, answers_with_citations=9, p95_latency_ms=100.0,
            refusal_rate=0.0,  # type: ignore[call-arg]
        ) if False else OperationalMetrics(
            questions=10, answers=10, answers_with_citations=9, p95_latency_ms=100.0,
        )


class _Probe:
    async def check(self, collection: str) -> VectorHealth:
        return VectorHealth(
            provider="qdrant", collection=collection, reachable=True, status="green",
            points_count=10, indexed_vectors_count=10, segments_count=1,
            optimizer_status="ok", memory_bytes=None, replicas=1, detail=None,
        )


async def _call(app, method, path, *, headers=None, body=b"", query=b""):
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
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload)


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "system_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_operations_dashboard_endpoint():
    app = create_admin_operations_app(OperationsDashboardService(_DashRepo()))
    status, payload = await _call(
        app, "GET", "/admin/operations/dashboard", headers=_headers(),
        query=b"window_minutes=60&top_n=5",
    )
    assert status == 200
    assert payload["metrics"]["empty_answer_rate"] == 0.25
    status, _ = await _call(
        app, "GET", "/admin/operations/dashboard", headers=_headers(),
        query=b"window_minutes=0",
    )
    assert status == 400
    status, _ = await _call(app, "GET", "/admin/operations/dashboard")
    assert status == 401


async def test_admin_slo_get_and_update_targets():
    app = create_admin_slo_app(SloService(_MetricsRepo(), settings=InMemorySettingsStore()))
    status, payload = await _call(
        app, "GET", "/admin/observability/slo", headers=_headers()
    )
    assert status == 200
    assert payload["slos"]["latency"]["compliant"] is True

    status, payload = await _call(
        app, "PUT", "/admin/observability/slo/targets", headers=_headers(),
        body=json.dumps({"citation_coverage_target": 0.95}).encode(),
    )
    assert status == 200
    assert payload["targets"]["citation_coverage_target"] == 0.95
    status, payload = await _call(
        app, "PUT", "/admin/observability/slo/targets",
        headers=_headers(**{"x-actor-type": "agent"}), body=b"{}",
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"


async def test_admin_vector_health_endpoint():
    app = create_admin_vector_health_app(
        VectorHealthService(_Probe(), clock=lambda: datetime(2026, 12, 23, tzinfo=UTC))
    )
    status, payload = await _call(
        app, "GET", "/admin/observability/vector-health", headers=_headers(),
        query=b"collection=kb_chunks",
    )
    assert status == 200
    assert payload["health"]["status"] == "green"
    assert payload["health"]["points_count"] == 10
    status, _ = await _call(app, "GET", "/admin/observability/vector-health")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/observability/vector-health",
        headers=_headers(**{"x-roles": "employee"}),
    )
    assert status == 403
