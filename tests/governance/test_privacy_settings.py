"""FR-12-16 隐私留存设置：默认关闭、角色鉴权、开启/关闭动作入审计。"""

from __future__ import annotations

from datetime import datetime

import pytest

from kb.audit.writer import AuditEvent
from kb.governance.privacy_settings import (
    PrivacySettingsError,
    PrivacySettingsService,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore


class _RecordingAudit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def append(self, event: AuditEvent, *, now: datetime | None = None) -> str:
        del now
        self.events.append(event)
        return str(len(self.events))


async def test_retention_defaults_off_and_requires_admin_to_change() -> None:
    audit = _RecordingAudit()
    service = PrivacySettingsService(InMemorySettingsStore(), audit=audit)

    assert await service.retain_raw_questions("t1") is False
    assert await service.retain_raw_questions("t1", default=True) is True

    with pytest.raises(SettingsWriteDenied):
        await service.set_retain_raw_questions(
            [ROLE_EMPLOYEE], "t1", enabled=True, updated_by="eve"
        )
    with pytest.raises(PrivacySettingsError):
        await service.set_retain_raw_questions(
            [ROLE_SYSTEM_ADMIN],
            "t1",
            enabled="yes",
            updated_by="admin",  # type: ignore[arg-type]
        )


async def test_enabling_and_disabling_retention_writes_audit_events() -> None:
    audit = _RecordingAudit()
    service = PrivacySettingsService(InMemorySettingsStore(), audit=audit)

    assert (
        await service.set_retain_raw_questions(
            [ROLE_SYSTEM_ADMIN], "t1", enabled=True, updated_by="admin"
        )
        is True
    )
    assert await service.retain_raw_questions("t1") is True
    assert await service.snapshot_for([ROLE_SYSTEM_ADMIN], "t1") == {"retain_raw_questions": True}

    await service.set_retain_raw_questions(
        [ROLE_SYSTEM_ADMIN], "t1", enabled=True, updated_by="admin"
    )
    await service.set_retain_raw_questions(
        [ROLE_SYSTEM_ADMIN], "t1", enabled=False, updated_by="admin"
    )

    assert [event.action for event in audit.events] == [
        "retain_raw_questions_enabled",
        "retain_raw_questions_disabled",
    ]
    assert audit.events[0].category == "admin"
    assert audit.events[0].tenant_id == "t1"
    assert audit.events[0].principal_id == "admin"
    assert audit.events[0].payload == {
        "setting": "privacy.retain_raw_questions",
        "enabled": True,
        "previous": False,
    }
