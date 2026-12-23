"""FR-14 生成式 AI 合规：禁答话题、AIGC 标识、拦截申诉留痕。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.audit.writer import AuditEvent
from kb.governance.ai_compliance import (
    AiComplianceError,
    AiComplianceService,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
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


def _service() -> tuple[AiComplianceService, _Audit]:
    audit = _Audit()
    return (
        AiComplianceService(
            InMemorySettingsStore(),
            audit=audit,
            clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
        ),
        audit,
    )


async def test_forbidden_topics_match_and_role_checks():
    service, audit = _service()
    assert await service.topics_for("t1") == ()
    with pytest.raises(SettingsWriteDenied):
        await service.update_topics([ROLE_EMPLOYEE], "t1", ["医疗"], updated_by="e")
    topics = await service.update_topics(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        [" 医疗建议 ", "股票预测", "医疗建议"],
        updated_by="admin",
    )
    assert topics == ("医疗建议", "股票预测")
    assert await service.match_forbidden("t1", "给我一些医疗建议") == "医疗建议"
    assert await service.match_forbidden("t1", "年假怎么请") is None
    assert [event.action for event in audit.events] == ["forbidden_topics_updated"]

    with pytest.raises(AiComplianceError):
        await service.update_topics([ROLE_SYSTEM_ADMIN], "t1", [""], updated_by="admin")


async def test_aigc_label_config_and_validation():
    service, _ = _service()
    default = await service.aigc_label_for("t1")
    assert default.enabled is False
    label = await service.update_aigc_label(
        [ROLE_SYSTEM_ADMIN], "t1", enabled=True, text="AI 生成内容", updated_by="admin"
    )
    assert label.enabled is True and label.text == "AI 生成内容"
    assert await service.aigc_label_for("t1") == label
    with pytest.raises(AiComplianceError):
        await service.update_aigc_label(
            [ROLE_SYSTEM_ADMIN], "t1", enabled=True, text="  ", updated_by="admin"
        )
    with pytest.raises(AiComplianceError):
        await service.update_aigc_label(
            [ROLE_SYSTEM_ADMIN], "t1", enabled="yes", text="x", updated_by="admin"  # type: ignore[arg-type]
        )


async def test_interception_appeal_writes_security_audit():
    service, audit = _service()
    await service.submit_appeal("t1", "qry_1", "alice", "这是正常业务问题")
    assert len(audit.events) == 1
    event = audit.events[0]
    assert event.category == "security"
    assert event.action == "interception_appeal"
    assert event.target_id == "qry_1"
    assert event.payload is not None
    assert event.payload["reason"] == "这是正常业务问题"

    with pytest.raises(AiComplianceError):
        await service.submit_appeal("t1", "qry_1", "alice", "")
    with pytest.raises(AiComplianceError):
        await service.submit_appeal("t1", "", "alice", "理由")
