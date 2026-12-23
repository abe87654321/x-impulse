"""FR-15 可观测性：Prometheus 指标导出、可配置安全告警。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.observability import (
    AlertRules,
    ObservabilityError,
    ObservabilityService,
    OperationalMetrics,
    render_prometheus,
)
from kb.governance.settings_service import ROLE_EMPLOYEE, ROLE_SYSTEM_ADMIN, SettingsWriteDenied
from kb.governance.settings_store import InMemorySettingsStore


class _Repo:
    def __init__(self, metrics: OperationalMetrics) -> None:
        self.metrics = metrics
        self.calls: list[tuple[str, int]] = []

    async def collect(self, tenant_id: str, *, window_minutes: int) -> OperationalMetrics:
        self.calls.append((tenant_id, window_minutes))
        return self.metrics


def _metrics(**overrides: object) -> OperationalMetrics:
    values: dict[str, object] = {
        "questions": 10,
        "answers": 10,
        "refusals": 2,
        "answers_with_citations": 8,
        "avg_latency_ms": 120.0,
        "p95_latency_ms": 300.0,
        "avg_ttft_ms": 40.0,
        "p95_ttft_ms": 90.0,
        "cache_entries": 4,
        "downvotes": 1,
        "suppression_entries": 3,
        "erasure_pending": 1,
        "erasure_failed": 0,
        "security_alerts": 0,
        "batch_extraction_alerts": 0,
        "suppression_hits": 2,
    }
    values.update(overrides)
    return OperationalMetrics(**values)  # type: ignore[arg-type]


async def test_prometheus_export_contains_core_metrics():
    repo = _Repo(_metrics())
    service = ObservabilityService(repo, clock=lambda: datetime(2026, 12, 23, tzinfo=UTC))
    text = await service.prometheus("t1", window_minutes=30)

    assert "# TYPE kb_questions_total counter" in text
    assert 'kb_questions_total{tenant="t1"} 10' in text
    assert 'kb_answers_total{tenant="t1"} 10' in text
    assert 'kb_refusals_total{tenant="t1"} 2' in text
    assert 'kb_refusal_rate{tenant="t1"} 0.2' in text
    assert 'kb_citation_coverage_ratio{tenant="t1"} 0.8' in text
    assert 'kb_answer_latency_ms_p95{tenant="t1"} 300.0' in text
    assert 'kb_query_cache_entries{tenant="t1"} 4' in text
    assert 'kb_suppression_list_entries{tenant="t1"} 3' in text
    assert repo.calls == [("t1", 30)]


def test_render_prometheus_handles_none_and_rate_denominators():
    text = render_prometheus(
        _metrics(
            questions=0,
            answers=0,
            refusals=0,
            answers_with_citations=0,
            avg_latency_ms=None,
            p95_latency_ms=None,
        ),
        tenant_id="t1",
    )
    assert 'kb_refusal_rate{tenant="t1"} 0.0' in text
    assert 'kb_answer_latency_ms_avg{tenant="t1"} 0.0' in text


async def test_alerts_follow_configurable_thresholds_and_role_checks():
    store = InMemorySettingsStore()
    repo = _Repo(
        _metrics(
            suppression_entries=60,
            security_alerts=12,
            batch_extraction_alerts=3,
            erasure_pending=5,
        )
    )
    service = ObservabilityService(repo, settings=store)
    alerts = await service.alerts("t1")
    assert {item["code"] for item in alerts} == {
        "suppression_growth",
        "security_alerts",
    }
    assert (await service.rules_for("t1")).suppression_growth_threshold == 50

    with pytest.raises(SettingsWriteDenied):
        await service.update_rules(
            [ROLE_EMPLOYEE], "t1", {"suppression_growth_threshold": 100}, updated_by="e"
        )
    rules = await service.update_rules(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"suppression_growth_threshold": 100, "security_alert_threshold": 20},
        updated_by="admin",
    )
    assert rules == AlertRules(
        suppression_growth_threshold=100,
        security_alert_threshold=20,
        erasure_backlog_threshold=20,
    )
    assert await service.alerts("t1") == ()
    assert await service.rules_for("t1") == rules

    with pytest.raises(ObservabilityError):
        await service.update_rules(
            [ROLE_SYSTEM_ADMIN], "t1", {"bogus": 1}, updated_by="admin"
        )
    with pytest.raises(ObservabilityError):
        await service.update_rules(
            [ROLE_SYSTEM_ADMIN], "t1", {"security_alert_threshold": 0}, updated_by="admin"
        )


async def test_prometheus_rejects_invalid_window():
    service = ObservabilityService(_Repo(_metrics()))
    for bad in (0, -5, 20000):
        with pytest.raises(ObservabilityError):
            await service.prometheus("t1", window_minutes=bad)
