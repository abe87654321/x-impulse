"""反馈处理闭环 —— FR-08-07。

用户对答案点赞 / 点踩后写入 `feedback`；管理员可查看点踩记录、分配给专家、
跟踪 resolved / wontfix 闭环。状态迁移在服务层校验，关键动作写入审计日志。
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.audit.writer import AuditEvent, AuditStore
from kb.database import dsn_from_env

FEEDBACK_STATUSES = frozenset({"open", "assigned", "resolved", "wontfix"})


class FeedbackError(ValueError):
    """反馈请求非法。"""


class FeedbackNotFoundError(LookupError):
    """反馈记录不存在。"""


class InvalidFeedbackTransition(FeedbackError):
    """当前状态不允许该处理动作。"""


@dataclass(frozen=True)
class FeedbackRecord:
    feedback_id: str
    tenant_id: str
    answer_id: str
    principal_id: str
    rating: int
    reason: str | None
    status: str
    assigned_to: str | None
    resolution_note: str | None
    created_at: datetime
    updated_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "feedback_id": self.feedback_id,
            "tenant_id": self.tenant_id,
            "answer_id": self.answer_id,
            "principal_id": self.principal_id,
            "rating": self.rating,
            "reason": self.reason,
            "status": self.status,
            "assigned_to": self.assigned_to,
            "resolution_note": self.resolution_note,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class FeedbackRepository(Protocol):
    async def answer_exists(self, tenant_id: str, answer_id: str) -> bool: ...

    async def create(self, record: FeedbackRecord) -> FeedbackRecord: ...

    async def get(self, tenant_id: str, feedback_id: str) -> FeedbackRecord | None: ...

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        rating: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[FeedbackRecord]: ...

    async def update(
        self,
        tenant_id: str,
        feedback_id: str,
        *,
        status: str,
        assigned_to: str | None,
        resolution_note: str | None,
        updated_at: datetime,
    ) -> FeedbackRecord | None: ...


class InMemoryFeedbackRepository:
    def __init__(self) -> None:
        self._records: dict[tuple[str, str], FeedbackRecord] = {}
        self._answers: set[tuple[str, str]] = set()

    def add_answer(self, tenant_id: str, answer_id: str) -> None:
        self._answers.add((tenant_id, answer_id))

    async def answer_exists(self, tenant_id: str, answer_id: str) -> bool:
        return (tenant_id, answer_id) in self._answers

    async def create(self, record: FeedbackRecord) -> FeedbackRecord:
        self._records[(record.tenant_id, record.feedback_id)] = record
        return record

    async def get(self, tenant_id: str, feedback_id: str) -> FeedbackRecord | None:
        return self._records.get((tenant_id, feedback_id))

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        rating: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[FeedbackRecord]:
        items = [
            record
            for record in self._records.values()
            if record.tenant_id == tenant_id
            and (status is None or record.status == status)
            and (rating is None or record.rating == rating)
        ]
        items.sort(key=lambda item: (item.created_at, item.feedback_id), reverse=True)
        return items[offset : offset + limit]

    async def update(
        self,
        tenant_id: str,
        feedback_id: str,
        *,
        status: str,
        assigned_to: str | None,
        resolution_note: str | None,
        updated_at: datetime,
    ) -> FeedbackRecord | None:
        existing = self._records.get((tenant_id, feedback_id))
        if existing is None:
            return None
        updated = FeedbackRecord(
            feedback_id=existing.feedback_id,
            tenant_id=existing.tenant_id,
            answer_id=existing.answer_id,
            principal_id=existing.principal_id,
            rating=existing.rating,
            reason=existing.reason,
            status=status,
            assigned_to=assigned_to,
            resolution_note=resolution_note,
            created_at=existing.created_at,
            updated_at=updated_at,
        )
        self._records[(tenant_id, feedback_id)] = updated
        return updated


_ANSWER_EXISTS_SQL = """
SELECT 1 FROM answers WHERE tenant_id = $1 AND answer_id = $2
"""

_INSERT_SQL = """
INSERT INTO feedback
    (feedback_id, tenant_id, answer_id, principal_id, rating, reason, status,
     assigned_to, resolution_note, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
RETURNING feedback_id, tenant_id, answer_id, principal_id, rating, reason, status,
          assigned_to, resolution_note, created_at, updated_at
"""

_GET_SQL = """
SELECT feedback_id, tenant_id, answer_id, principal_id, rating, reason, status,
       assigned_to, resolution_note, created_at, updated_at
FROM feedback WHERE tenant_id = $1 AND feedback_id = $2
"""

_LIST_SQL = """
SELECT feedback_id, tenant_id, answer_id, principal_id, rating, reason, status,
       assigned_to, resolution_note, created_at, updated_at
FROM feedback
WHERE tenant_id = $1
  AND ($2::text IS NULL OR status = $2)
  AND ($3::smallint IS NULL OR rating = $3)
ORDER BY created_at DESC, feedback_id DESC
LIMIT $4 OFFSET $5
"""

_UPDATE_SQL = """
UPDATE feedback
SET status = $3, assigned_to = $4, resolution_note = $5, updated_at = $6
WHERE tenant_id = $1 AND feedback_id = $2
RETURNING feedback_id, tenant_id, answer_id, principal_id, rating, reason, status,
          assigned_to, resolution_note, created_at, updated_at
"""


class PostgresFeedbackRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def answer_exists(self, tenant_id: str, answer_id: str) -> bool:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_ANSWER_EXISTS_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        return row is not None

    async def create(self, record: FeedbackRecord) -> FeedbackRecord:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_SQL,
                record.feedback_id,
                record.tenant_id,
                record.answer_id,
                record.principal_id,
                record.rating,
                record.reason,
                record.status,
                record.assigned_to,
                record.resolution_note,
                record.created_at,
                record.updated_at,
            )
        finally:
            await conn.close()
        return _to_record(row)

    async def get(self, tenant_id: str, feedback_id: str) -> FeedbackRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, feedback_id)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        rating: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[FeedbackRecord]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_SQL, tenant_id, status, rating, limit, offset)
        finally:
            await conn.close()
        return [_to_record(row) for row in rows]

    async def update(
        self,
        tenant_id: str,
        feedback_id: str,
        *,
        status: str,
        assigned_to: str | None,
        resolution_note: str | None,
        updated_at: datetime,
    ) -> FeedbackRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _UPDATE_SQL,
                tenant_id,
                feedback_id,
                status,
                assigned_to,
                resolution_note,
                updated_at,
            )
        finally:
            await conn.close()
        return None if row is None else _to_record(row)


def _to_record(row: asyncpg.Record) -> FeedbackRecord:
    return FeedbackRecord(
        feedback_id=str(row["feedback_id"]),
        tenant_id=str(row["tenant_id"]),
        answer_id=str(row["answer_id"]),
        principal_id=str(row["principal_id"]),
        rating=int(row["rating"]),
        reason=None if row["reason"] is None else str(row["reason"]),
        status=str(row["status"]),
        assigned_to=None if row["assigned_to"] is None else str(row["assigned_to"]),
        resolution_note=(
            None if row["resolution_note"] is None else str(row["resolution_note"])
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class FeedbackService:
    def __init__(
        self,
        repository: FeedbackRepository,
        *,
        audit: AuditStore | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._audit = audit
        self._clock = clock or (lambda: datetime.now(UTC))

    async def submit(
        self,
        tenant_id: str,
        answer_id: str,
        principal_id: str,
        rating: int,
        reason: str | None = None,
    ) -> FeedbackRecord:
        if rating not in (1, -1):
            raise FeedbackError("rating 只能是 1 或 -1")
        if not principal_id:
            raise FeedbackError("缺少反馈人")
        if reason is not None and not isinstance(reason, str):
            raise FeedbackError("reason 必须是字符串")
        if not await self._repo.answer_exists(tenant_id, answer_id):
            raise FeedbackError("答案不存在")
        now = self._clock()
        record = FeedbackRecord(
            feedback_id=f"fb_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            answer_id=answer_id,
            principal_id=principal_id,
            rating=rating,
            reason=reason,
            status="open",
            assigned_to=None,
            resolution_note=None,
            created_at=now,
            updated_at=now,
        )
        return await self._repo.create(record)

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        rating: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[FeedbackRecord]:
        if status is not None and status not in FEEDBACK_STATUSES:
            raise FeedbackError(f"未知反馈状态：{status}")
        if rating is not None and rating not in (1, -1):
            raise FeedbackError("rating 只能是 1 或 -1")
        if limit <= 0 or limit > 1000:
            raise FeedbackError("limit 必须在 1..1000 之间")
        if offset < 0:
            raise FeedbackError("offset 不得为负")
        return await self._repo.list(
            tenant_id, status=status, rating=rating, limit=limit, offset=offset
        )

    async def get(self, tenant_id: str, feedback_id: str) -> FeedbackRecord:
        record = await self._repo.get(tenant_id, feedback_id)
        if record is None:
            raise FeedbackNotFoundError(feedback_id)
        return record

    async def assign(
        self,
        tenant_id: str,
        feedback_id: str,
        expert_id: str,
        *,
        actor_id: str | None = None,
    ) -> FeedbackRecord:
        if not isinstance(expert_id, str) or not expert_id.strip():
            raise FeedbackError("expert_id 不能为空")
        existing = await self.get(tenant_id, feedback_id)
        if existing.status not in {"open", "assigned"}:
            raise InvalidFeedbackTransition(f"状态 {existing.status} 不能分配")
        updated = await self._repo.update(
            tenant_id,
            feedback_id,
            status="assigned",
            assigned_to=expert_id.strip(),
            resolution_note=existing.resolution_note,
            updated_at=self._clock(),
        )
        if updated is None:
            raise FeedbackNotFoundError(feedback_id)
        await self._audit_action(
            updated,
            action="feedback_assigned",
            actor_id=actor_id,
            payload={"expert_id": updated.assigned_to, "from_status": existing.status},
        )
        return updated

    async def resolve(
        self,
        tenant_id: str,
        feedback_id: str,
        note: str,
        *,
        actor_id: str | None = None,
    ) -> FeedbackRecord:
        if not isinstance(note, str) or not note.strip():
            raise FeedbackError("resolved 需要填写处理说明")
        existing = await self.get(tenant_id, feedback_id)
        if existing.status != "assigned":
            raise InvalidFeedbackTransition("只有已分配的反馈可以标记为 resolved")
        updated = await self._repo.update(
            tenant_id,
            feedback_id,
            status="resolved",
            assigned_to=existing.assigned_to,
            resolution_note=note.strip(),
            updated_at=self._clock(),
        )
        if updated is None:
            raise FeedbackNotFoundError(feedback_id)
        await self._audit_action(
            updated,
            action="feedback_resolved",
            actor_id=actor_id,
            payload={"expert_id": updated.assigned_to, "from_status": existing.status},
        )
        return updated

    async def wontfix(
        self,
        tenant_id: str,
        feedback_id: str,
        note: str | None = None,
        *,
        actor_id: str | None = None,
    ) -> FeedbackRecord:
        if note is not None and not isinstance(note, str):
            raise FeedbackError("note 必须是字符串")
        existing = await self.get(tenant_id, feedback_id)
        if existing.status not in {"open", "assigned"}:
            raise InvalidFeedbackTransition("只有未关闭的反馈可以标记为 wontfix")
        updated = await self._repo.update(
            tenant_id,
            feedback_id,
            status="wontfix",
            assigned_to=existing.assigned_to,
            resolution_note=None if note is None else note.strip() or None,
            updated_at=self._clock(),
        )
        if updated is None:
            raise FeedbackNotFoundError(feedback_id)
        await self._audit_action(
            updated,
            action="feedback_wontfix",
            actor_id=actor_id,
            payload={"from_status": existing.status},
        )
        return updated

    async def _audit_action(
        self,
        record: FeedbackRecord,
        *,
        action: str,
        actor_id: str | None,
        payload: dict[str, object],
    ) -> None:
        if self._audit is None:
            return
        await self._audit.append(
            AuditEvent(
                category="admin",
                action=action,
                tenant_id=record.tenant_id,
                principal_id=actor_id,
                actor_id=actor_id,
                target_type="feedback",
                target_id=record.feedback_id,
                payload={"answer_id": record.answer_id, "status": record.status, **payload},
            ),
            now=self._clock(),
        )


__all__ = [
    "FEEDBACK_STATUSES",
    "FeedbackError",
    "FeedbackNotFoundError",
    "FeedbackRecord",
    "FeedbackRepository",
    "FeedbackService",
    "InMemoryFeedbackRepository",
    "InvalidFeedbackTransition",
    "PostgresFeedbackRepository",
]
