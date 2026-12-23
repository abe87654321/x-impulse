"""敏感词与处理策略管理 —— FR-08-05。

规则持久化在 `service_settings`（键 `content_safety.rules`）；默认空列表。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from kb.generation.content_policy import CONTENT_STRATEGIES, ContentRule
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

CONTENT_SAFETY_KEY = "content_safety.rules"


class ContentSafetyError(ValueError):
    """敏感词规则非法。"""


class ContentSafetyService:
    def __init__(
        self,
        store: SettingsStore,
        *,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
    ) -> None:
        self._store = store
        self._writers = writers
        self._readers = readers

    async def rules_for(self, tenant_id: str) -> tuple[ContentRule, ...]:
        stored = await self._store.load(tenant_id)
        raw = stored.get(CONTENT_SAFETY_KEY)
        if raw is None:
            return ()
        return _parse_rules(raw)

    async def snapshot_for(self, roles: Sequence[str], tenant_id: str) -> dict[str, object]:
        self._require(roles, self._readers, "读取敏感词设置")
        rules = await self.rules_for(tenant_id)
        return {"rules": [{"word": rule.word, "strategy": rule.strategy} for rule in rules]}

    async def update_rules(
        self,
        roles: Sequence[str],
        tenant_id: str,
        rules: object,
        *,
        updated_by: str,
    ) -> tuple[ContentRule, ...]:
        self._require(roles, self._writers, "修改敏感词设置")
        parsed = _parse_rules(rules)
        await self._store.put(
            tenant_id,
            CONTENT_SAFETY_KEY,
            [{"word": rule.word, "strategy": rule.strategy} for rule in parsed],
            updated_by,
        )
        return parsed

    @staticmethod
    def _require(roles: Sequence[str], allowed: frozenset[str], action: str) -> None:
        if not any(role in allowed for role in roles):
            raise SettingsWriteDenied(f"当前角色无权{action}")


def _parse_rules(raw: object) -> tuple[ContentRule, ...]:
    if not isinstance(raw, list):
        raise ContentSafetyError("规则必须是列表")
    rules: list[ContentRule] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise ContentSafetyError("规则项必须是对象")
        word = item.get("word")
        strategy = item.get("strategy")
        if not isinstance(word, str) or not word.strip():
            raise ContentSafetyError("敏感词必须是非空字符串")
        if not isinstance(strategy, str) or strategy not in CONTENT_STRATEGIES:
            raise ContentSafetyError(f"未知处理策略：{strategy}")
        rules.append(
            ContentRule(word=word.strip(), strategy=strategy)  # type: ignore[arg-type]
        )
    return tuple(rules)


__all__ = [
    "CONTENT_SAFETY_KEY",
    "ContentSafetyError",
    "ContentSafetyService",
]
