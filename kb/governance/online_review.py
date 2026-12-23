"""线上抽检 —— FR-10-04。

按可配置比例（`evaluation.online_sample_rate`）对线上答案确定性抽样，生成待人工
评审任务；专家/管理员记录 1~5 分评分与备注，完成抽检闭环。
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Sequence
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

SAMPLE_RATE_KEY = "evaluation.online_sample_rate"
REVIEW_STATUSES = frozenset({"pending", "reviewed"})
DEFAULT_REVIEW_WRITERS = frozenset(
    {ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN, ROLE_EXPERT}
)
DEFAULT_REVIEW_READERS = frozenset(
    {
        ROLE_KNOWLEDGE_ADMIN,
        ROLE_SYSTEM_ADMIN,
        ROLE_EXPERT,
        ROLE_SECURITY_AUDITOR,
        ROLE_IMPLEMENTATION_CONSULTANT,
    }
)


class OnlineReviewError(ValueError):
    """线上抽检请求非法。"""


class OnlineReviewNotFound(LookupError):
    """抽检样本不存在。"""


@dataclass(frozen=True)
class ReviewSample:
    sample_id: str
    tenant_id: str
    answer_id: str
    query_id: str
    status: str
    sample_rate: float
    reviewer_id: str | None
    score: int | None
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None

    def to_dict(self) -> dict[str, object]:
        return {
            "sample_id": self.sample_id,
            "tenant_id": self.tenant_id,
            "answer_id": self.answer_id,
            "query_id": self.query_id,
            "status": self.status,
            "sample_rate": self.sample_rate,
            "reviewer_id": self.reviewer_id,
            "score": self.score,
            "review_note": self.review_note,
            "created_at": self.created_at.isoformat(),
            "reviewed_at": (
                None if self.reviewed_at is None else self.reviewed_at.isoformat()
            ),
        }


class OnlineReviewRepository(Protocol):
    async def create(self, record: ReviewSample) -> ReviewSample: ...

    async def get(self, tenant_id: str, sample_id: str) -> ReviewSample | None: ...

    async def get_by_answer(
        self, tenant_id: str, answer_id: str
    ) -> ReviewSample | None: ...

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ReviewSample]: ...

    async def review(
        self,
        tenant_id: str,
        sample_id: str,
        *,
        reviewer_id: str,
        score: int,
        review_note: str | None,
        reviewed_at: datetime,
    ) -> ReviewSample | None: ...


class InMemoryOnlineReviewRepository:
    def __init__(self) -> None:
        self._records: dict[tuple[str, str], ReviewSample] = {}

    async def create(self, record: ReviewSample) -> ReviewSample:
        self._records[(record.tenant_id, record.sample_id)] = record
        return record

    async def get(self, tenant_id: str, sample_id: str) -> ReviewSample | None:
        return self._records.get((tenant_id, sample_id))

    async def get_by_answer(
        self, tenant_id: str, answer_id: str
    ) -> ReviewSample | None:
        for record in self._records.values():
            if record.tenant_id == tenant_id and record.answer_id == answer_id:
                return record
        return None

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ReviewSample]:
        items = [
            item
            for item in self._records.values()
            if item.tenant_id == tenant_id
            and (status is None or item.status == status)
        ]
        items.sort(key=lambda item: (item.created_at, item.sample_id), reverse=True)
        return items[offset : offset + limit]

    async def review(
        self,
        tenant_id: str,
        sample_id: str,
        *,
        reviewer_id: str,
        score: int,
        review_note: str | None,
        reviewed_at: datetime,
    ) -> ReviewSample | None:
        existing = self._records.get((tenant_id, sample_id))
        if existing is None:
            return None
        updated = ReviewSample(
            sample_id=existing.sample_id,
            tenant_id=existing.tenant_id,
            answer_id=existing.answer_id,
            query_id=existing.query_id,
            status="reviewed",
            sample_rate=existing.sample_rate,
            reviewer_id=reviewer_id,
            score=score,
            review_note=review_note,
            created_at=existing.created_at,
            reviewed_at=reviewed_at,
        )
        self._records[(tenant_id, sample_id)] = updated
        return updated


_COLUMNS = """
sample_id, tenant_id, answer_id, query_id, status, sample_rate, reviewer_id,
score, review_note, created_at, reviewed_at
"""
_INSERT_SQL = f"""
INSERT INTO online_review_samples
    (sample_id, tenant_id, answer_id, query_id, status, sample_rate, reviewer_id,
     score, review_note, created_at, reviewed_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
RETURNING {_COLUMNS}
"""  # noqa: S608
_GET_SQL = f"""
SELECT {_COLUMNS} FROM online_review_samples
WHERE tenant_id = $1 AND sample_id = $2
"""  # noqa: S608
_GET_BY_ANSWER_SQL = f"""
SELECT {_COLUMNS} FROM online_review_samples
WHERE tenant_id = $1 AND answer_id = $2
"""  # noqa: S608
_LIST_SQL = f"""
SELECT {_COLUMNS} FROM online_review_samples
WHERE tenant_id = $1 AND ($2::text IS NULL OR status = $2)
ORDER BY created_at DESC, sample_id DESC LIMIT $3 OFFSET $4
"""  # noqa: S608
_REVIEW_SQL = f"""
UPDATE online_review_samples
SET status = 'reviewed', reviewer_id = $3, score = $4, review_note = $5,
    reviewed_at = $6
WHERE tenant_id = $1 AND sample_id = $2 AND status = 'pending'
RETURNING {_COLUMNS}
"""  # noqa: S608


class PostgresOnlineReviewRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def create(self, record: ReviewSample) -> ReviewSample:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_SQL,
                record.sample_id,
                record.tenant_id,
                record.answer_id,
                record.query_id,
                record.status,
                record.sample_rate,
                record.reviewer_id,
                record.score,
                record.review_note,
                record.created_at,
                record.reviewed_at,
            )
        finally:
            await conn.close()
        return _to_record(row)

    async def get(self, tenant_id: str, sample_id: str) -> ReviewSample | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, sample_id)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def get_by_answer(
        self, tenant_id: str, answer_id: str
    ) -> ReviewSample | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_BY_ANSWER_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def list(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ReviewSample]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_SQL, tenant_id, status, limit, offset)
        finally:
            await conn.close()
        return [_to_record(row) for row in rows]

    async def review(
        self,
        tenant_id: str,
        sample_id: str,
        *,
        reviewer_id: str,
        score: int,
        review_note: str | None,
        reviewed_at: datetime,
    ) -> ReviewSample | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _REVIEW_SQL,
                tenant_id,
                sample_id,
                reviewer_id,
                score,
                review_note,
                reviewed_at,
            )
        finally:
            await conn.close()
        return None if row is None else _to_record(row)


def _to_record(row: asyncpg.Record) -> ReviewSample:
    return ReviewSample(
        sample_id=str(row["sample_id"]),
        tenant_id=str(row["tenant_id"]),
        answer_id=str(row["answer_id"]),
        query_id=str(row["query_id"]),
        status=str(row["status"]),
        sample_rate=float(row["sample_rate"]),
        reviewer_id=None if row["reviewer_id"] is None else str(row["reviewer_id"]),
        score=None if row["score"] is None else int(row["score"]),
        review_note=None if row["review_note"] is None else str(row["review_note"]),
        created_at=row["created_at"],
        reviewed_at=row["reviewed_at"],
    )


class OnlineSamplingService:
    def __init__(
        self,
        repository: OnlineReviewRepository,
        *,
        settings: SettingsStore,
        audit: AuditStore | None = None,
        writers: frozenset[str] = DEFAULT_REVIEW_WRITERS,
        readers: frozenset[str] = DEFAULT_REVIEW_READERS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._settings = settings
        self._audit = audit
        self._writers = writers
        self._readers = readers
        self._clock = clock or (lambda: datetime.now(UTC))

    async def sample_rate_for(self, tenant_id: str) -> float:
        stored = await self._settings.load(tenant_id)
        raw = stored.get(SAMPLE_RATE_KEY)
        if raw is None:
            return 0.0
        return _parse_rate(raw)

    async def update_sample_rate(
        self,
        roles: Sequence[str],
        tenant_id: str,
        rate: object,
        *,
        updated_by: str,
    ) -> float:
        self._require(roles, self._writers, "修改抽检比例")
        parsed = _parse_rate(rate)
        await self._settings.put(
            tenant_id, SAMPLE_RATE_KEY, parsed, updated_by
        )
        await self._audit_event(
            tenant_id,
            action="online_sample_rate_updated",
            principal_id=updated_by,
            target_type="settings",
            target_id=SAMPLE_RATE_KEY,
            payload={"sample_rate": parsed},
        )
        return parsed

    async def maybe_sample(
        self,
        tenant_id: str,
        query_id: str,
        answer_id: str,
        *,
        rate: float | None = None,
    ) -> ReviewSample | None:
        resolved_rate = await self.sample_rate_for(tenant_id) if rate is None else rate
        if resolved_rate <= 0:
            return None
        if await self._repo.get_by_answer(tenant_id, answer_id) is not None:
            return None
        digest = hashlib.sha256(
            f"{tenant_id}\x00{answer_id}".encode()
        ).hexdigest()
        bucket = int(digest[:8], 16) / 0xFFFFFFFF
        if bucket >= resolved_rate:
            return None
        record = ReviewSample(
            sample_id=f"smp_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            answer_id=answer_id,
            query_id=query_id,
            status="pending",
            sample_rate=resolved_rate,
            reviewer_id=None,
            score=None,
            review_note=None,
            created_at=self._clock(),
            reviewed_at=None,
        )
        return await self._repo.create(record)

    async def list_samples(
        self,
        roles: Sequence[str],
        tenant_id: str,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ReviewSample]:
        self._require(roles, self._readers, "查看抽检样本")
        if status is not None and status not in REVIEW_STATUSES:
            raise OnlineReviewError(f"未知状态：{status}")
        if limit <= 0 or limit > 1000:
            raise OnlineReviewError("limit 必须在 1..1000 之间")
        if offset < 0:
            raise OnlineReviewError("offset 不得为负")
        return await self._repo.list(
            tenant_id, status=status, limit=limit, offset=offset
        )

    async def get_sample(
        self, roles: Sequence[str], tenant_id: str, sample_id: str
    ) -> ReviewSample:
        self._require(roles, self._readers, "查看抽检样本")
        record = await self._repo.get(tenant_id, sample_id)
        if record is None:
            raise OnlineReviewNotFound(sample_id)
        return record

    async def review_sample(
        self,
        roles: Sequence[str],
        tenant_id: str,
        sample_id: str,
        score: object,
        note: object,
        *,
        reviewer_id: str,
    ) -> ReviewSample:
        self._require(roles, self._writers, "评审抽检样本")
        if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
            raise OnlineReviewError("score 必须是 1..5 的整数")
        if note is not None and not isinstance(note, str):
            raise OnlineReviewError("note 必须是字符串")
        existing = await self._repo.get(tenant_id, sample_id)
        if existing is None:
            raise OnlineReviewNotFound(sample_id)
        if existing.status != "pending":
            raise OnlineReviewError("样本已评审")
        now = self._clock()
        updated = await self._repo.review(
            tenant_id,
            sample_id,
            reviewer_id=reviewer_id,
            score=score,
            review_note=None if note is None else note.strip() or None,
            reviewed_at=now,
        )
        if updated is None:
            raise OnlineReviewNotFound(sample_id)
        await self._audit_event(
            tenant_id,
            action="online_sample_reviewed",
            principal_id=reviewer_id,
            target_type="review_sample",
            target_id=sample_id,
            payload={"answer_id": updated.answer_id, "score": score},
        )
        return updated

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
                category="admin",
                action=action,
                tenant_id=tenant_id,
                principal_id=principal_id,
                actor_id=principal_id,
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


def _parse_rate(raw: object) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise OnlineReviewError("sample_rate 必须是 0..1 的数字")
    value = float(raw)
    if not 0.0 <= value <= 1.0:
        raise OnlineReviewError("sample_rate 必须在 0..1 之间")
    return value


__all__ = [
    "DEFAULT_REVIEW_READERS",
    "DEFAULT_REVIEW_WRITERS",
    "SAMPLE_RATE_KEY",
    "InMemoryOnlineReviewRepository",
    "OnlineReviewError",
    "OnlineReviewNotFound",
    "OnlineReviewRepository",
    "OnlineSamplingService",
    "PostgresOnlineReviewRepository",
    "ReviewSample",
]
