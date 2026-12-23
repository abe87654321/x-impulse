"""管理面可观测性 API 与 /metrics 暴露（FR-15）。"""

from __future__ import annotations

import json

from kb.api.admin_observability import create_admin_observability_app
from kb.api.app import create_app
from kb.governance.observability import ObservabilityService, OperationalMetrics
from kb.governance.settings_store import InMemorySettingsStore


class _Repo:
    async def collect(self, tenant_id: str, *, window_minutes: int):  # noqa: ANN201
        del tenant_id, window_minutes
        return OperationalMetrics(
            questions=5,
            answers=5,
            refusals=1,
            answers_with_citations=4,
            avg_latency_ms=100.0,
            p95_latency_ms=200.0,
            avg_ttft_ms=30.0,
            p95_ttft_ms=60.0,
            cache_entries=2,
            downvotes=1,
            suppression_entries=1,
            erasure_pending=0,
            erasure_failed=0,
            security_alerts=0,
            batch_extraction_alerts=0,
            suppression_hits=0,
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
    return status, payload.decode()


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "system_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_observability_alerts_and_rules():
    service = ObservabilityService(_Repo(), settings=InMemorySettingsStore())
    app = create_admin_observability_app(service)

    status, raw = await _call(app, "GET", "/admin/observability/alerts", headers=_headers())
    assert status == 200
    payload = json.loads(raw)
    assert payload["alerts"] == []
    assert payload["rules"]["suppression_growth_threshold"] == 50

    status, raw = await _call(
        app,
        "PUT",
        "/admin/observability/alerts/rules",
        headers=_headers(),
        body=json.dumps({"suppression_growth_threshold": 10}).encode(),
    )
    assert status == 200
    assert json.loads(raw)["rules"]["suppression_growth_threshold"] == 10

    status, raw = await _call(
        app,
        "PUT",
        "/admin/observability/alerts/rules",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=json.dumps({"suppression_growth_threshold": 10}).encode(),
    )
    assert status == 403
    assert json.loads(raw)["error"] == "agent_execution_forbidden"

    status, _ = await _call(app, "GET", "/admin/observability/alerts")
    assert status == 401
    status, _ = await _call(
        app,
        "GET",
        "/admin/observability/alerts",
        headers=_headers(**{"x-roles": "employee"}),
    )
    assert status == 403


async def test_app_metrics_endpoint_exposes_prometheus_text():
    service = ObservabilityService(_Repo(), settings=InMemorySettingsStore())

    class _NoopChat:
        async def ask(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
            raise AssertionError

    app = create_app(_NoopChat(), observability=service)  # type: ignore[arg-type]
    status, text = await _call(app, "GET", "/metrics")
    assert status == 200
    assert "# TYPE kb_questions_total counter" in text
    assert 'kb_questions_total{tenant="default"} 5' in text

    status, _ = await _call(
        create_app(_NoopChat(), observability=service),  # type: ignore[arg-type]
        "GET",
        "/metrics",
        query=b"tenant_id=t1&window_minutes=15",
    )
    assert status == 200
