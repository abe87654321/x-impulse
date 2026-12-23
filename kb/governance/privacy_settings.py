"""隐私设置 —— FR-12-16 提间原文留存开关。

默认不留存原文；只有管理员通过管理面显式开启才允许留存，且开启 / 关闭动作本身
写入独立审计事件（`category=admin`）。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from kb.audit.writer import AuditEvent, AuditStore
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

RETAIN_RAW_QUESTIONS_KEY = "privacy.retain_raw_questions"


class PrivacySettingsError(ValueError):
    """隐私设置取值非法。"""


class PrivacySettingsService:
    def __init__(
        self,
        store: SettingsStore,
        *,
        audit: AuditStore | None = None,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
    ) -> None:
        self._store = store
        self._audit = audit
        self._writers = writers
        self._readers = readers

    async def retain_raw_questions(self, tenant_id: str, *, default: bool = False) -> bool:
        stored = await self._store.load(tenant_id)
        raw = stored.get(RETAIN_RAW_QUESTIONS_KEY)
        if raw is None:
            return default
        if not isinstance(raw, bool):
            raise PrivacySettingsError("privacy.retain_raw_questions 必须是布尔值")
        return raw

    async def snapshot_for(self, roles: Sequence[str], tenant_id: str) -> dict[str, object]:
        self._require(roles, self._readers, "读取隐私设置")
        return {"retain_raw_questions": await self.retain_raw_questions(tenant_id, default=False)}

    async def set_retain_raw_questions(
        self,
        roles: Sequence[str],
        tenant_id: str,
        *,
        enabled: bool,
        updated_by: str,
    ) -> bool:
        self._require(roles, self._writers, "修改隐私设置")
        if not isinstance(enabled, bool):
            raise PrivacySettingsError("retain_raw_questions 必须是布尔值")
        previous = await self.retain_raw_questions(tenant_id, default=False)
        await self._store.put(tenant_id, RETAIN_RAW_QUESTIONS_KEY, enabled, updated_by)
        if self._audit is not None and enabled != previous:
            action = "retain_raw_questions_enabled" if enabled else "retain_raw_questions_disabled"
            await self._audit.append(
                AuditEvent(
                    category="admin",
                    action=action,
                    tenant_id=tenant_id,
                    principal_id=updated_by,
                    target_type="tenant",
                    target_id=tenant_id,
                    payload={
                        "setting": RETAIN_RAW_QUESTIONS_KEY,
                        "enabled": enabled,
                        "previous": previous,
                    },
                ),
                now=datetime.now(UTC),
            )
        return enabled

    @staticmethod
    def _require(roles: Sequence[str], allowed: frozenset[str], action: str) -> None:
        if not any(role in allowed for role in roles):
            raise SettingsWriteDenied(f"当前角色无权{action}")


__all__ = [
    "RETAIN_RAW_QUESTIONS_KEY",
    "PrivacySettingsError",
    "PrivacySettingsService",
]
