"""FR-08-07 反馈处理：提交、分配、解决/不处理闭环、非法迁移与审计。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.audit.writer import AuditEvent
from kb.governance.feedback import (
    FeedbackError,
    FeedbackNotFoundError,
    FeedbackService,
    InMemoryFeedbackRepository,
    InvalidFeedbackTransition,
)


class _Audit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def append(self, event: AuditEvent, *, now=None):  # noqa: ANN001, ANN201
        del now
        self.events.append(event)
        return str(len(self.events))


def _service() -> tuple[FeedbackService, InMemoryFeedbackRepository, _Audit]:
    repo = InMemoryFeedbackRepository()
    repo.add_answer("t1", "ans_1")
    audit = _Audit()
    service = FeedbackService(
        repo,
        audit=audit,
        clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
    )
    return service, repo, audit


async def test_feedback_submit_and_list_downvotes():
    service, _, _ = _service()

    created = await service.submit("t1", "ans_1", "alice", -1, "答案过期")
    assert created.status == "open"
    assert created.rating == -1

    items = await service.list("t1", rating=-1)
    assert [item.feedback_id for item in items] == [created.feedback_id]
    assert await service.list("other") == []

    with pytest.raises(FeedbackError):
        await service.submit("t1", "missing", "alice", -1)
    with pytest.raises(FeedbackError):
        await service.submit("t1", "ans_1", "alice", 0)


async def test_feedback_assign_resolve_workflow_and_audit():
    service, _, audit = _service()
    record = await service.submit("t1", "ans_1", "alice", -1)

    assigned = await service.assign(
        "t1", record.feedback_id, "expert_1", actor_id="admin_1"
    )
    assert assigned.status == "assigned"
    assert assigned.assigned_to == "expert_1"

    resolved = await service.resolve(
        "t1", record.feedback_id, "已补充制度文档", actor_id="expert_1"
    )
    assert resolved.status == "resolved"
    assert resolved.resolution_note == "已补充制度文档"

    assert [event.action for event in audit.events] == [
        "feedback_assigned",
        "feedback_resolved",
    ]
    assert audit.events[0].category == "admin"
    assert audit.events[0].target_id == record.feedback_id

    with pytest.raises(InvalidFeedbackTransition):
        await service.assign("t1", record.feedback_id, "expert_2")
    with pytest.raises(InvalidFeedbackTransition):
        await service.resolve("t1", record.feedback_id, "再次解决")


async def test_feedback_wontfix_and_missing():
    service, _, _ = _service()
    record = await service.submit("t1", "ans_1", "alice", -1)

    fixed = await service.wontfix("t1", record.feedback_id, "重复问题")
    assert fixed.status == "wontfix"
    assert fixed.resolution_note == "重复问题"

    with pytest.raises(FeedbackNotFoundError):
        await service.get("t1", "fb_missing")
    with pytest.raises(InvalidFeedbackTransition):
        await service.wontfix("t1", record.feedback_id)

    assigned = await service.submit("t1", "ans_1", "bob", -1)
    with pytest.raises(InvalidFeedbackTransition):
        await service.resolve("t1", assigned.feedback_id, "未分配不能解决")
