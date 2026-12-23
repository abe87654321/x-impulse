"""FR-15-06 运营视角看板与 FR-15-07 SLO。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.observability import OperationalMetrics
from kb.governance.operations_dashboard import (
    OperationsDashboardService,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore
from kb.governance.slo import SloService, SloTargets


class _DashRepo:
    async def load(self, tenant_id, *, since, top_n, low_confidence_threshold):  # noqa: ANN001, ANN201
        del tenant_id, since, top_n, low_confidence_threshold
        return {
            "answers": 10,
            "empty_answers": 2,
            "confidence_samples": 4,
            "low_confidence_answers": 1,
            "downvoted_answers": 3,
            "retrieval_failures": [
                {"text_hash": "h1", "sample_question": None, "question_count": 4,
                 "top_refusal_reason": "no_evidence"}
            ],
        }


class _Gaps:
    async def report(self, tenant_id, *, start=None, end=None, min_count=1, limit=5):  # noqa: ANN001, ANN201
        del tenant_id, start, end, min_count, limit

        class _Report:
            def to_dict(self):  # noqa: ANN202
                return {"gaps": [{"text_hash": "h1", "question_count": 4}]}

        return _Report()


async def test_operations_dashboard_computes_rates_and_top_failures():
    service = OperationsDashboardService(_DashRepo(), gaps=_Gaps())
    report = await service.report("t1", window_minutes=60, top_n=5)
    assert report["metrics"]["empty_answer_rate"] == 0.2
    assert report["metrics"]["low_confidence_ratio"] == 0.25
    assert report["metrics"]["downvote_rate"] == 0.3
    assert report["retrieval_failures"][0]["text_hash"] == "h1"
    assert report["blind_spots"][0]["question_count"] == 4
    with pytest.raises(ValueError):
        await service.report("t1", window_minutes=0)


class _MetricsRepo:
    def __init__(self, metrics: OperationalMetrics) -> None:
        self.metrics = metrics

    async def collect(self, tenant_id, *, window_minutes):  # noqa: ANN001, ANN201
        del tenant_id, window_minutes
        return self.metrics


async def test_slo_targets_report_and_role_checks():
    store = InMemorySettingsStore()
    repo = _MetricsRepo(
        OperationalMetrics(
            questions=100,
            answers=100,
            refusals=0,
            answers_with_citations=80,
            avg_latency_ms=100.0,
            p95_latency_ms=2500.0,
        )
    )
    service = SloService(repo, settings=store)
    assert await service.targets_for("t1") == SloTargets()
    with pytest.raises(SettingsWriteDenied):
        await service.update_targets(
            [ROLE_EMPLOYEE], "t1", {"latency_p95_target_ms": 2000}, updated_by="e"
        )
    await service.update_targets(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"latency_p95_target_ms": 2000, "citation_coverage_target": 0.9},
        updated_by="admin",
    )
    report = await service.report([ROLE_SYSTEM_ADMIN], "t1")
    slos = report["slos"]
    assert slos["latency"]["compliant"] is False
    assert slos["citation_coverage"]["compliant"] is False
    assert slos["availability"]["compliant"] is True
    assert report["alerts"]
    with pytest.raises(ValueError):
        await service.update_targets(
            [ROLE_SYSTEM_ADMIN], "t1", {"availability_target": 1.5}, updated_by="admin"
        )
