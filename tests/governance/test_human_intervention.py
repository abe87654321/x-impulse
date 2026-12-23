"""FR-14-07 人工干预：答案下架与紧急停用某类问答。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.audit.writer import AuditEvent
from kb.governance.human_intervention import (
    HumanInterventionService,
    InMemoryTakedownRepository,
    InterventionError,
    InterventionNotFound,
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


def _service() -> tuple[HumanInterventionService, InMemoryTakedownRepository, _Audit]:
    repo = InMemoryTakedownRepository()
    repo.add_answer("t1", "ans_1")
    audit = _Audit()
    service = HumanInterventionService(
        repo,
        settings=InMemorySettingsStore(),
        audit=audit,
        clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
    )
    return service, repo, audit


async def test_answer_takedown_records_audit_and_is_idempotent():
    service, _, audit = _service()
    with pytest.raises(SettingsWriteDenied):
        await service.takedown_answer("t1", "ans_1", "过期", actor_id="e", roles=[ROLE_EMPLOYEE])
    record = await service.takedown_answer(
        "t1", "ans_1", "内容过期", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
    )
    assert record.answer_id == "ans_1"
    assert record.reason == "内容过期"
    again = await service.takedown_answer(
        "t1", "ans_1", "重复", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
    )
    assert again == record
    assert [event.action for event in audit.events] == ["answer_taken_down"]
    assert len(await service.list_takedowns("t1")) == 1
    with pytest.raises(InterventionNotFound):
        await service.takedown_answer(
            "t1", "ans_missing", "x", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
        )
    with pytest.raises(InterventionError):
        await service.takedown_answer(
            "t1", "ans_1", "  ", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
        )


async def test_qa_kill_switch_config_match_and_audit():
    service, _, audit = _service()
    assert await service.kill_switches_for("t1") == ()
    with pytest.raises(SettingsWriteDenied):
        await service.set_kill_switch(
            "t1", "医疗", enabled=True, reason="合规紧急停用", actor_id="e", roles=[ROLE_EMPLOYEE]
        )
    switches = await service.set_kill_switch(
        "t1", " 医疗建议 ", enabled=True, reason="合规紧急停用",
        actor_id="expert", roles=[ROLE_EXPERT],
    )
    assert switches[0].keyword == "医疗建议"
    matched = await service.match_disabled_qa("t1", "给我一些医疗建议")
    assert matched is not None and matched.keyword == "医疗建议"
    assert await service.match_disabled_qa("t1", "年假怎么请") is None
    await service.set_kill_switch(
        "t1", "医疗建议", enabled=False, reason="复核恢复", actor_id="admin",
        roles=[ROLE_SYSTEM_ADMIN],
    )
    assert await service.match_disabled_qa("t1", "给我一些医疗建议") is None
    assert [event.action for event in audit.events].count("qa_kill_switch_updated") == 2
    with pytest.raises(InterventionError):
        await service.set_kill_switch(
            "t1", "", enabled=True, reason="x", actor_id="admin", roles=[ROLE_SYSTEM_ADMIN]
        )
