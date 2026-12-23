"""FR-08-06 精选问答：审核流程、失效时间与命中过滤。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from kb.audit.writer import AuditEvent
from kb.governance.curated_qa import (
    CuratedQaError,
    CuratedQaNotFoundError,
    CuratedQaService,
    InMemoryCuratedQaRepository,
)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


class _Audit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def append(self, event: AuditEvent, *, now=None):  # noqa: ANN001, ANN201
        del now
        self.events.append(event)
        return str(len(self.events))


def _service() -> tuple[CuratedQaService, _Audit]:
    audit = _Audit()
    return (
        CuratedQaService(
            InMemoryCuratedQaRepository(),
            audit=audit,
            clock=lambda: NOW,
        ),
        audit,
    )


async def test_curated_qa_review_workflow_and_audit():
    service, audit = _service()
    created = await service.create(
        "t1",
        question_pattern="年假怎么请？",
        answer_text="在 OA 提交年假申请。",
        owner_id="hr",
        citations=[{"doc_id": "doc_1"}],
        actor_id="admin",
    )
    assert created.review_state == "needs_review"
    assert await service.match("t1", "年假怎么请？") is None

    active = await service.review("t1", created.qa_id, "active", actor_id="reviewer")
    assert active.review_state == "active"
    matched = await service.match("t1", " 年假怎么请？ ")
    assert matched is not None and matched.qa_id == created.qa_id

    retired = await service.review("t1", created.qa_id, "retired")
    assert retired.review_state == "retired"
    assert await service.match("t1", "年假怎么请？") is None
    assert [event.action for event in audit.events] == [
        "curated_qa_created",
        "curated_qa_reviewed",
        "curated_qa_reviewed",
    ]


async def test_curated_qa_update_resets_review_and_expiry_filters_match():
    service, _ = _service()
    created = await service.create(
        "t1",
        question_pattern="报销标准？",
        answer_text="按差旅制度。",
        owner_id="finance",
    )
    await service.review("t1", created.qa_id, "active")
    updated = await service.update(
        "t1", created.qa_id, {"answer_text": "按最新差旅制度。"}
    )
    assert updated.review_state == "needs_review"

    await service.review("t1", created.qa_id, "active")
    expired = await service.update(
        "t1",
        created.qa_id,
        {"effective_until": (NOW - timedelta(seconds=1)).isoformat()},
    )
    assert expired.effective_until is not None
    assert await service.match("t1", "报销标准？") is None
    assert await service.list("t1", active_only=True) == []
    assert len(await service.list("t1", active_only=False)) == 1

    future = await service.update(
        "t1", created.qa_id, {"effective_until": (NOW + timedelta(days=1)).isoformat()}
    )
    assert future.effective_until == NOW + timedelta(days=1)
    assert await service.match("t1", "报销标准？") is not None


async def test_curated_qa_validation_and_missing():
    service, _ = _service()
    with pytest.raises(CuratedQaError):
        await service.create("t1", question_pattern="", answer_text="a", owner_id="o")
    with pytest.raises(CuratedQaError):
        await service.create("t1", question_pattern="q", answer_text="a", owner_id="")
    with pytest.raises(CuratedQaNotFoundError):
        await service.get("t1", "qa_missing")
    created = await service.create(
        "t1", question_pattern="q", answer_text="a", owner_id="o"
    )
    with pytest.raises(CuratedQaError):
        await service.review("t1", created.qa_id, "bogus")
    with pytest.raises(CuratedQaError):
        await service.update("t1", created.qa_id, {"bogus": 1})
    with pytest.raises(CuratedQaError):
        await service.list("t1", review_state="bogus")
