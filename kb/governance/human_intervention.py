"""人工干预机制 —— FR-14-07。

- 答案下架：专家/管理员把指定答案标记为已下架并记录理由与操作者（审计 + 表）；
- 紧急停用某类问答：配置停用关键词，命中的提问直接拒答并写安全审计；
- 专家复核沿用反馈处理流程（FR-08-07）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.audit.writer import AuditEvent, AuditStore
from kb.database import dsn_from_env
from kb.governance.settings_service import (
    ROLE_EXPERT,
    ROLE_IMPLEMENTATION_CONSULTANT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

KILL_SWITCH_KEY = "intervention.qa_kill_switches"

DEFAULT_INTERVENTION_WRITERS = frozenset(
    {ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN, ROLE_EXPERT}
)
DEFAULT_INTERVENTION_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_EXPERT,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


class InterventionError(ValueError):
    """人工干预请求非法。"""


class InterventionNotFound(LookupError):
    """目标答案或记录不存在。"""


@dataclass(frozen=True)
class AnswerTakedown:
    tenant_id: str
    answer_id: str
    reason: str
    taken_down_by: str
    created_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "tenant_id": self.tenant_id,
            "answer_id": self.answer_id,
            "reason": self.reason,
            "taken_down_by": self.taken_down_by,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class KillSwitch:
    keyword: str
    enabled: bool
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {"keyword": self.keyword, "enabled": self.enabled, "reason": self.reason}


class TakedownRepository(Protocol):
    async def answer_exists(self, tenant_id: str, answer_id: str) -> bool: ...

    async def create(self, record: AnswerTakedown) -> AnswerTakedown: ...

    async def get(self, tenant_id: str, answer_id: str) -> AnswerTakedown | None: ...

    async def list(self, tenant_id: str, *, limit: int = 100) -> list[AnswerTakedown]: ...


class InMemoryTakedownRepository:
    def __init__(self) -> None:
        self._answers: set[tuple[str, str]] = set()
        self._takedowns: dict[tuple[str, str], AnswerTakedown] = {}

    def add_answer(self, tenant_id: str, answer_id: str) -> None:
        self._answers.add((tenant_id, answer_id))

    async def answer_exists(self, tenant_id: str, answer_id: str) -> bool:
        return (tenant_id, answer_id) in self._answers

    async def create(self, record: AnswerTakedown) -> AnswerTakedown:
        self._takedowns[(record.tenant_id, record.answer_id)] = record
        return record

    async def get(self, tenant_id: str, answer_id: str) -> AnswerTakedown | None:
        return self._takedowns.get((tenant_id, answer_id))

    async def list(self, tenant_id: str, *, limit: int = 100) -> list[AnswerTakedown]:
        items = [item for item in self._takedowns.values() if item.tenant_id == tenant_id]
        items.sort(key=lambda item: (item.created_at, item.answer_id), reverse=True)
        return items[:limit]


_ANSWER_EXISTS_SQL = "SELECT 1 FROM answers WHERE tenant_id = $1 AND answer_id = $2"
_INSERT_SQL = """
INSERT INTO answer_takedowns (tenant_id, answer_id, reason, taken_down_by, created_at)
VALUES ($1, $2, $3, $4, $5)
RETURNING tenant_id, answer_id, reason, taken_down_by, created_at
"""
_GET_SQL = """
SELECT tenant_id, answer_id, reason, taken_down_by, created_at
FROM answer_takedowns WHERE tenant_id = $1 AND answer_id = $2
"""
_LIST_SQL = """
SELECT tenant_id, answer_id, reason, taken_down_by, created_at
FROM answer_takedowns WHERE tenant_id = $1
ORDER BY created_at DESC, answer_id DESC LIMIT $2
"""


class PostgresTakedownRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def answer_exists(self, tenant_id: str, answer_id: str) -> bool:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_ANSWER_EXISTS_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        return row is not None

    async def create(self, record: AnswerTakedown) -> AnswerTakedown:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_SQL,
                record.tenant_id,
                record.answer_id,
                record.reason,
                record.taken_down_by,
                record.created_at,
            )
        finally:
            await conn.close()
        return _to_record(row)

    async def get(self, tenant_id: str, answer_id: str) -> AnswerTakedown | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def list(self, tenant_id: str, *, limit: int = 100) -> list[AnswerTakedown]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_SQL, tenant_id, limit)
        finally:
            await conn.close()
        return [_to_record(row) for row in rows]


def _to_record(row: asyncpg.Record) -> AnswerTakedown:
    return AnswerTakedown(
        tenant_id=str(row["tenant_id"]),
        answer_id=str(row["answer_id"]),
        reason=str(row["reason"]),
        taken_down_by=str(row["taken_down_by"]),
        created_at=row["created_at"],
    )


class HumanInterventionService:
    def __init__(
        self,
        repository: TakedownRepository,
        *,
        settings: SettingsStore | None = None,
        audit: AuditStore | None = None,
        writers: frozenset[str] = DEFAULT_INTERVENTION_WRITERS,
        readers: frozenset[str] = DEFAULT_INTERVENTION_READERS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._settings = settings
        self._audit = audit
        self._writers = writers
        self._readers = readers
        self._clock = clock or (lambda: datetime.now(UTC))

    async def takedown_answer(
        self,
        tenant_id: str,
        answer_id: str,
        reason: str,
        *,
        actor_id: str,
        roles: Sequence[str],
    ) -> AnswerTakedown:
        self._require(roles, self._writers, "下架答案")
        clean_reason = _require_text(reason, "reason")
        if not isinstance(answer_id, str) or not answer_id.strip():
            raise InterventionError("缺少 answer_id")
        answer_id = answer_id.strip()
        existing = await self._repo.get(tenant_id, answer_id)
        if existing is not None:
            return existing
        if not await self._repo.answer_exists(tenant_id, answer_id):
            raise InterventionNotFound(answer_id)
        record = AnswerTakedown(
            tenant_id=tenant_id,
            answer_id=answer_id,
            reason=clean_reason,
            taken_down_by=actor_id,
            created_at=self._clock(),
        )
        created = await self._repo.create(record)
        await self._audit_event(
            tenant_id,
            action="answer_taken_down",
            principal_id=actor_id,
            target_type="answer",
            target_id=answer_id,
            payload={"reason": clean_reason},
        )
        return created

    async def get_takedown(self, tenant_id: str, answer_id: str) -> AnswerTakedown:
        record = await self._repo.get(tenant_id, answer_id)
        if record is None:
            raise InterventionNotFound(answer_id)
        return record

    async def list_takedowns(
        self, tenant_id: str, *, roles: Sequence[str] | None = None, limit: int = 100
    ) -> list[AnswerTakedown]:
        if roles is not None:
            self._require(roles, self._readers, "查看答案下架记录")
        if limit <= 0 or limit > 1000:
            raise InterventionError("limit 必须在 1..1000 之间")
        return await self._repo.list(tenant_id, limit=limit)

    async def kill_switches_for(self, tenant_id: str) -> tuple[KillSwitch, ...]:
        if self._settings is None:
            return ()
        stored = await self._settings.load(tenant_id)
        raw = stored.get(KILL_SWITCH_KEY)
        if raw is None:
            return ()
        return _parse_switches(raw)

    async def set_kill_switch(
        self,
        tenant_id: str,
        keyword: str,
        *,
        enabled: bool,
        reason: str,
        actor_id: str,
        roles: Sequence[str],
    ) -> tuple[KillSwitch, ...]:
        self._require(roles, self._writers, "调整问答停用开关")
        if not isinstance(enabled, bool):
            raise InterventionError("enabled 必须是布尔值")
        clean_keyword = _require_text(keyword, "keyword")
        clean_reason = _require_text(reason, "reason")
        current = list(await self.kill_switches_for(tenant_id))
        updated = KillSwitch(keyword=clean_keyword, enabled=enabled, reason=clean_reason)
        replaced = False
        merged: list[KillSwitch] = []
        for item in current:
            if item.keyword.casefold() == clean_keyword.casefold():
                merged.append(updated)
                replaced = True
            else:
                merged.append(item)
        if not replaced:
            merged.append(updated)
        if self._settings is None:
            raise InterventionError("未配置设置存储")
        await self._settings.put(
            tenant_id,
            KILL_SWITCH_KEY,
            [item.to_dict() for item in merged],
            actor_id,
        )
        await self._audit_event(
            tenant_id,
            action="qa_kill_switch_updated",
            principal_id=actor_id,
            target_type="settings",
            target_id=KILL_SWITCH_KEY,
            payload={"keyword": clean_keyword, "enabled": enabled, "reason": clean_reason},
        )
        return tuple(merged)

    async def match_disabled_qa(
        self, tenant_id: str, question: str
    ) -> KillSwitch | None:
        if not isinstance(question, str) or not question.strip():
            return None
        lowered = question.casefold()
        for switch in await self.kill_switches_for(tenant_id):
            if switch.enabled and switch.keyword.casefold() in lowered:
                return switch
        return None

    async def record_blocked(
        self,
        tenant_id: str,
        *,
        query_id: str,
        keyword: str,
        principal_id: str | None = None,
    ) -> None:
        await self._audit_event(
            tenant_id,
            action="qa_class_disabled_blocked",
            principal_id=principal_id,
            target_type="query",
            target_id=query_id,
            payload={"keyword": keyword},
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
                category=(
                    "admin"
                    if action.endswith("_updated") or action == "answer_taken_down"
                    else "security"
                ),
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


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InterventionError(f"{name} 不能为空")
    return value.strip()


def _parse_switches(raw: object) -> tuple[KillSwitch, ...]:
    if not isinstance(raw, list):
        raise InterventionError("问答停用开关必须是列表")
    switches: list[KillSwitch] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise InterventionError("问答停用开关项必须是对象")
        keyword = _require_text(item.get("keyword"), "keyword")
        reason = _require_text(item.get("reason"), "reason")
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise InterventionError("enabled 必须是布尔值")
        switches.append(KillSwitch(keyword=keyword, enabled=enabled, reason=reason))
    return tuple(switches)


__all__ = [
    "DEFAULT_INTERVENTION_READERS",
    "DEFAULT_INTERVENTION_WRITERS",
    "KILL_SWITCH_KEY",
    "AnswerTakedown",
    "HumanInterventionService",
    "InMemoryTakedownRepository",
    "InterventionError",
    "InterventionNotFound",
    "KillSwitch",
    "PostgresTakedownRepository",
    "TakedownRepository",
]
