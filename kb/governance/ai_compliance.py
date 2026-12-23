"""生成式 AI 专项合规 —— FR-14。

- FR-14-08 禁答话题：可配置禁答关键词清单，命中即拒答并记录安全审计事件；
- FR-14-04 拦截留痕与误拦申诉：拦截事件写 audit_log；申诉接口写审计；
- FR-14-06 AIGC 标识：可配置对外输出的 AI 生成标识文本。
设置存 `service_settings`（`compliance.forbidden_topics` / `compliance.aigc_label`）。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from kb.audit.writer import AuditEvent, AuditStore
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

FORBIDDEN_TOPICS_KEY = "compliance.forbidden_topics"
AIGC_LABEL_KEY = "compliance.aigc_label"
DEFAULT_AIGC_TEXT = "本回答由 AI 生成，仅供参考。"


class AiComplianceError(ValueError):
    """生成式 AI 合规配置非法。"""


@dataclass(frozen=True)
class AigcLabel:
    enabled: bool
    text: str

    def to_dict(self) -> dict[str, object]:
        return {"enabled": self.enabled, "text": self.text}


class AuditAppender(Protocol):
    async def append(self, event: AuditEvent, *, now: datetime | None = None) -> str: ...


class AiComplianceService:
    def __init__(
        self,
        store: SettingsStore,
        *,
        audit: AuditAppender | AuditStore | None = None,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._audit = audit
        self._writers = writers
        self._readers = readers
        self._clock = clock or (lambda: datetime.now(UTC))

    async def topics_for(self, tenant_id: str) -> tuple[str, ...]:
        stored = await self._store.load(tenant_id)
        raw = stored.get(FORBIDDEN_TOPICS_KEY)
        if raw is None:
            return ()
        return _parse_topics(raw)

    async def snapshot_for(
        self, roles: Sequence[str], tenant_id: str
    ) -> dict[str, object]:
        self._require(roles, self._readers, "读取合规设置")
        topics = await self.topics_for(tenant_id)
        label = await self.aigc_label_for(tenant_id)
        return {"forbidden_topics": list(topics), "aigc_label": label.to_dict()}

    async def update_topics(
        self,
        roles: Sequence[str],
        tenant_id: str,
        topics: object,
        *,
        updated_by: str,
    ) -> tuple[str, ...]:
        self._require(roles, self._writers, "修改禁答话题")
        parsed = _parse_topics(topics)
        await self._store.put(
            tenant_id, FORBIDDEN_TOPICS_KEY, list(parsed), updated_by
        )
        await self._audit_event(
            tenant_id,
            action="forbidden_topics_updated",
            principal_id=updated_by,
            target_type="settings",
            target_id=FORBIDDEN_TOPICS_KEY,
            payload={"count": len(parsed)},
        )
        return parsed

    async def match_forbidden(self, tenant_id: str, question: str) -> str | None:
        if not isinstance(question, str) or not question.strip():
            return None
        lowered = question.casefold()
        for topic in await self.topics_for(tenant_id):
            if topic.casefold() in lowered:
                return topic
        return None

    async def record_blocked(
        self,
        tenant_id: str,
        *,
        query_id: str,
        topic: str,
        principal_id: str | None = None,
    ) -> None:
        await self._audit_event(
            tenant_id,
            action="forbidden_topic_blocked",
            principal_id=principal_id,
            target_type="query",
            target_id=query_id,
            payload={"topic": topic},
        )

    async def aigc_label_for(self, tenant_id: str) -> AigcLabel:
        stored = await self._store.load(tenant_id)
        raw = stored.get(AIGC_LABEL_KEY)
        if raw is None:
            return AigcLabel(enabled=False, text=DEFAULT_AIGC_TEXT)
        if not isinstance(raw, dict):
            raise AiComplianceError("AIGC 标识配置必须是对象")
        enabled = raw.get("enabled", False)
        text = raw.get("text", DEFAULT_AIGC_TEXT)
        if not isinstance(enabled, bool):
            raise AiComplianceError("enabled 必须是布尔值")
        if not isinstance(text, str) or not text.strip():
            raise AiComplianceError("AIGC 标识文本不能为空")
        return AigcLabel(enabled=enabled, text=text.strip())

    async def update_aigc_label(
        self,
        roles: Sequence[str],
        tenant_id: str,
        *,
        enabled: object,
        text: object,
        updated_by: str,
    ) -> AigcLabel:
        self._require(roles, self._writers, "修改 AIGC 标识")
        if not isinstance(enabled, bool):
            raise AiComplianceError("enabled 必须是布尔值")
        if not isinstance(text, str) or not text.strip():
            raise AiComplianceError("AIGC 标识文本不能为空")
        label = AigcLabel(enabled=enabled, text=text.strip())
        await self._store.put(
            tenant_id, AIGC_LABEL_KEY, label.to_dict(), updated_by
        )
        await self._audit_event(
            tenant_id,
            action="aigc_label_updated",
            principal_id=updated_by,
            target_type="settings",
            target_id=AIGC_LABEL_KEY,
            payload={"enabled": enabled},
        )
        return label

    async def submit_appeal(
        self,
        tenant_id: str,
        query_id: str,
        principal_id: str,
        reason: str,
    ) -> None:
        if not isinstance(query_id, str) or not query_id.strip():
            raise AiComplianceError("缺少 query_id")
        if not isinstance(reason, str) or not reason.strip():
            raise AiComplianceError("申诉理由不能为空")
        await self._audit_event(
            tenant_id,
            action="interception_appeal",
            principal_id=principal_id,
            target_type="query",
            target_id=query_id.strip(),
            payload={"reason": reason.strip()},
        )

    async def _audit_event(
        self,
        tenant_id: str,
        *,
        action: str,
        principal_id: str | None,
        target_type: str,
        target_id: str,
        payload: dict[str, object],
    ) -> None:
        if self._audit is None:
            return
        await self._audit.append(
            AuditEvent(
                category="security",
                action=action,
                tenant_id=tenant_id,
                principal_id=principal_id,
                actor_id=None,
                target_type=target_type,
                target_id=target_id,
                payload=payload,
            ),
            now=self._clock(),
        )

    @staticmethod
    def _require(roles: Sequence[str], allowed: frozenset[str], action: str) -> None:
        if not any(role in allowed for role in roles):
            raise SettingsWriteDenied(f"当前角色无权{action}")


def _parse_topics(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise AiComplianceError("禁答话题必须是列表")
    seen: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise AiComplianceError("禁答话题必须是非空字符串")
        cleaned = item.strip()
        if cleaned not in seen:
            seen.append(cleaned)
    return tuple(seen)


__all__ = [
    "AIGC_LABEL_KEY",
    "DEFAULT_AIGC_TEXT",
    "FORBIDDEN_TOPICS_KEY",
    "AigcLabel",
    "AiComplianceError",
    "AiComplianceService",
]
