"""FR-08-05 敏感词管理：设置持久化、校验与角色鉴权。"""

from __future__ import annotations

import pytest

from kb.generation.content_policy import ContentRule
from kb.governance.content_safety import (
    ContentSafetyError,
    ContentSafetyService,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore


async def test_content_safety_rules_default_empty_and_require_admin() -> None:
    service = ContentSafetyService(InMemorySettingsStore())

    assert await service.rules_for("t1") == ()

    with pytest.raises(SettingsWriteDenied):
        await service.update_rules(
            [ROLE_EMPLOYEE], "t1", [{"word": "x", "strategy": "redact"}], updated_by="eve"
        )

    rules = await service.update_rules(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        [
            {"word": "报销", "strategy": "redact"},
            {"word": "密码", "strategy": "refuse"},
            {"word": "内部", "strategy": "alert"},
        ],
        updated_by="admin",
    )
    assert rules == (
        ContentRule(word="报销", strategy="redact"),
        ContentRule(word="密码", strategy="refuse"),
        ContentRule(word="内部", strategy="alert"),
    )
    assert await service.rules_for("t1") == rules
    assert await service.snapshot_for([ROLE_SYSTEM_ADMIN], "t1") == {
        "rules": [
            {"word": "报销", "strategy": "redact"},
            {"word": "密码", "strategy": "refuse"},
            {"word": "内部", "strategy": "alert"},
        ]
    }
    assert await service.rules_for("other") == ()


async def test_content_safety_rejects_invalid_rules() -> None:
    service = ContentSafetyService(InMemorySettingsStore())
    for bad in (
        [{"word": "", "strategy": "redact"}],
        [{"word": "x", "strategy": "ignore"}],
        [{"strategy": "redact"}],
        "not-a-list",
    ):
        with pytest.raises(ContentSafetyError):
            await service.update_rules(
                [ROLE_SYSTEM_ADMIN],
                "t1",
                bad,  # type: ignore[arg-type]
                updated_by="admin",
            )
