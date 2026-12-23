"""FR-10-04 线上抽检：按比例抽样、人工评审与评分记录。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.audit.writer import AuditEvent
from kb.governance.online_review import (
    InMemoryOnlineReviewRepository,
    OnlineReviewError,
    OnlineReviewNotFound,
    OnlineSamplingService,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_EXPERT,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore


class _Audit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def append(self, event: AuditEvent, *, now=None):  # noqa: ANN001, ANN201
        del now
        self.events.append(event)
        return str(len(self.events))


def _service() -> tuple[OnlineSamplingService, _Audit]:
    audit = _Audit()
    return (
        OnlineSamplingService(
            InMemoryOnlineReviewRepository(),
            settings=InMemorySettingsStore(),
            audit=audit,
            clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
        ),
        audit,
    )


async def test_sampling_rate_is_configurable_and_deterministic():
    service, audit = _service()
    assert await service.sample_rate_for("t1") == 0.0
    assert await service.maybe_sample("t1", "qry_1", "ans_1") is None

    with pytest.raises(SettingsWriteDenied):
        await service.update_sample_rate(
            [ROLE_EMPLOYEE], "t1", 1.0, updated_by="e"
        )
    await service.update_sample_rate(
        [ROLE_SYSTEM_ADMIN], "t1", 1.0, updated_by="admin"
    )
    first = await service.maybe_sample("t1", "qry_1", "ans_1")
    assert first is not None
    assert first.status == "pending"
    # 未达比例不重复抽同一 answer
    assert await service.maybe_sample("t1", "qry_1", "ans_1") is None
    assert any(e.action == "online_sample_rate_updated" for e in audit.events)

    with pytest.raises(OnlineReviewError):
        await service.update_sample_rate(
            [ROLE_SYSTEM_ADMIN], "t1", 1.5, updated_by="admin"
        )


async def test_manual_review_records_score_and_validates():
    service, _ = _service()
    await service.update_sample_rate([ROLE_SYSTEM_ADMIN], "t1", 1.0, updated_by="admin")
    sample = await service.maybe_sample("t1", "qry_1", "ans_1")
    assert sample is not None

    pending = await service.list_samples([ROLE_SYSTEM_ADMIN], "t1", status="pending")
    assert [item.sample_id for item in pending] == [sample.sample_id]
    with pytest.raises(SettingsWriteDenied):
        await service.list_samples([ROLE_EMPLOYEE], "t1")
    with pytest.raises(SettingsWriteDenied):
        await service.review_sample(
            [ROLE_EMPLOYEE], "t1", sample.sample_id, 5, "good", reviewer_id="e"
        )

    reviewed = await service.review_sample(
        [ROLE_EXPERT], "t1", sample.sample_id, 4, "回答准确", reviewer_id="expert_1"
    )
    assert reviewed.status == "reviewed"
    assert reviewed.score == 4
    assert reviewed.reviewer_id == "expert_1"

    with pytest.raises(OnlineReviewError):
        await service.review_sample(
            [ROLE_EXPERT], "t1", sample.sample_id, 6, "x", reviewer_id="expert_1"
        )
    with pytest.raises(OnlineReviewError):
        await service.review_sample(
            [ROLE_EXPERT], "t1", sample.sample_id, 4, "x", reviewer_id="expert_1"
        )
    with pytest.raises(OnlineReviewNotFound):
        await service.review_sample(
            [ROLE_EXPERT], "t1", "samp_missing", 4, "x", reviewer_id="expert_1"
        )
