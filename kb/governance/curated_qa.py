"""精选问答管理 —— FR-08-06。

维护标准问答对（问题模式 / 标准答案 / 引用 / 负责人 / 失效时间），
新建与内容修改进入 `needs_review`，经审核后 `active` 才对外生效，
`retired` 为下架状态；过期（effective_until 已到）的条目不参与命中。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol, cast

import asyncpg

from kb.audit.writer import AuditEvent, AuditStore
from kb.database import dsn_from_env

REVIEW_STATES = frozenset({"active", "needs_review", "retired"})
_UPDATABLE_FIELDS = frozenset(
    {"question_pattern", "answer_text", "citations", "owner_id", "effective_until"}
)


class CuratedQaError(ValueError):
    """精选问答请求非法。"""


class CuratedQaNotFoundError(LookupError):
    """精选问答不存在。"""


@dataclass(frozen=True)
class CuratedQaRecord:
    qa_id: str
    tenant_id: str
    question_pattern: str
    answer_text: str
    citations: tuple[dict[str, object], ...]
    owner_id: str
    effective_until: datetime | None
    review_state: str
    created_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "qa_id": self.qa_id,
            "tenant_id": self.tenant_id,
            "question_pattern": self.question_pattern,
            "answer_text": self.answer_text,
            "citations": [dict(item) for item in self.citations],
            "owner_id": self.owner_id,
            "effective_until": (
                None if self.effective_until is None else self.effective_until.isoformat()
            ),
            "review_state": self.review_state,
            "created_at": self.created_at.isoformat(),
        }


class CuratedQaRepository(Protocol):
    async def create(self, record: CuratedQaRecord) -> CuratedQaRecord: ...

    async def get(self, tenant_id: str, qa_id: str) -> CuratedQaRecord | None: ...

    async def list(
        self,
        tenant_id: str,
        *,
        review_state: str | None = None,
        active_only: bool = False,
        now: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CuratedQaRecord]: ...

    async def save(self, record: CuratedQaRecord) -> CuratedQaRecord | None: ...

    async def find_active(
        self, tenant_id: str, question_pattern: str, now: datetime
    ) -> CuratedQaRecord | None: ...


class InMemoryCuratedQaRepository:
    def __init__(self) -> None:
        self._records: dict[tuple[str, str], CuratedQaRecord] = {}

    async def create(self, record: CuratedQaRecord) -> CuratedQaRecord:
        self._records[(record.tenant_id, record.qa_id)] = record
        return record

    async def get(self, tenant_id: str, qa_id: str) -> CuratedQaRecord | None:
        return self._records.get((tenant_id, qa_id))

    async def list(
        self,
        tenant_id: str,
        *,
        review_state: str | None = None,
        active_only: bool = False,
        now: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CuratedQaRecord]:
        moment = now or datetime.now(UTC)
        items = []
        for record in self._records.values():
            if record.tenant_id != tenant_id:
                continue
            if review_state is not None and record.review_state != review_state:
                continue
            if active_only and not _is_effective(record, moment):
                continue
            items.append(record)
        items.sort(key=lambda item: (item.created_at, item.qa_id), reverse=True)
        return items[offset : offset + limit]

    async def save(self, record: CuratedQaRecord) -> CuratedQaRecord | None:
        key = (record.tenant_id, record.qa_id)
        if key not in self._records:
            return None
        self._records[key] = record
        return record

    async def find_active(
        self, tenant_id: str, question_pattern: str, now: datetime
    ) -> CuratedQaRecord | None:
        target = _normalize(question_pattern)
        for record in self._records.values():
            if (
                record.tenant_id == tenant_id
                and _is_effective(record, now)
                and _normalize(record.question_pattern) == target
            ):
                return record
        return None


_COLUMNS = """
qa_id, tenant_id, question_pattern, answer_text, citations, owner_id,
effective_until, review_state, created_at
"""

_INSERT_SQL = f"""
INSERT INTO curated_qa
    (qa_id, tenant_id, question_pattern, answer_text, citations, owner_id,
     effective_until, review_state, created_at)
VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, $9)
RETURNING {_COLUMNS}
"""  # noqa: S608 - 列清单为静态常量
_GET_SQL = f"SELECT {_COLUMNS} FROM curated_qa WHERE tenant_id = $1 AND qa_id = $2"  # noqa: S608

_SAVE_SQL = f"""
UPDATE curated_qa
SET question_pattern = $3, answer_text = $4, citations = $5::jsonb,
    owner_id = $6, effective_until = $7, review_state = $8
WHERE tenant_id = $1 AND qa_id = $2
RETURNING {_COLUMNS}
"""  # noqa: S608

_LIST_SQL = f"""
SELECT {_COLUMNS}
FROM curated_qa
WHERE tenant_id = $1
  AND ($2::text IS NULL OR review_state = $2)
  AND (NOT $3::boolean OR (review_state = 'active'
       AND (effective_until IS NULL OR effective_until > $4)))
ORDER BY created_at DESC, qa_id DESC
LIMIT $5 OFFSET $6
"""  # noqa: S608

_FIND_ACTIVE_SQL = f"""
SELECT {_COLUMNS}
FROM curated_qa
WHERE tenant_id = $1
  AND review_state = 'active'
  AND (effective_until IS NULL OR effective_until > $3)
  AND lower(btrim(question_pattern)) = lower(btrim($2))
ORDER BY created_at DESC, qa_id DESC
LIMIT 1
"""  # noqa: S608


class PostgresCuratedQaRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def create(self, record: CuratedQaRecord) -> CuratedQaRecord:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_SQL,
                record.qa_id,
                record.tenant_id,
                record.question_pattern,
                record.answer_text,
                json.dumps(list(record.citations), ensure_ascii=False),
                record.owner_id,
                record.effective_until,
                record.review_state,
                record.created_at,
            )
        finally:
            await conn.close()
        return _to_record(row)

    async def get(self, tenant_id: str, qa_id: str) -> CuratedQaRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, qa_id)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def list(
        self,
        tenant_id: str,
        *,
        review_state: str | None = None,
        active_only: bool = False,
        now: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CuratedQaRecord]:
        moment = now or datetime.now(UTC)
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(
                _LIST_SQL, tenant_id, review_state, active_only, moment, limit, offset
            )
        finally:
            await conn.close()
        return [_to_record(row) for row in rows]

    async def save(self, record: CuratedQaRecord) -> CuratedQaRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _SAVE_SQL,
                record.tenant_id,
                record.qa_id,
                record.question_pattern,
                record.answer_text,
                json.dumps(list(record.citations), ensure_ascii=False),
                record.owner_id,
                record.effective_until,
                record.review_state,
            )
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def find_active(
        self, tenant_id: str, question_pattern: str, now: datetime
    ) -> CuratedQaRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_FIND_ACTIVE_SQL, tenant_id, question_pattern, now)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)


def _decode_citations(value: object) -> tuple[dict[str, object], ...]:
    if isinstance(value, str):
        loaded = json.loads(value)
    else:
        loaded = value
    if not isinstance(loaded, list):
        return ()
    return tuple(dict(item) for item in loaded if isinstance(item, Mapping))


def _to_record(row: asyncpg.Record) -> CuratedQaRecord:
    return CuratedQaRecord(
        qa_id=str(row["qa_id"]),
        tenant_id=str(row["tenant_id"]),
        question_pattern=str(row["question_pattern"]),
        answer_text=str(row["answer_text"]),
        citations=_decode_citations(row["citations"]),
        owner_id=str(row["owner_id"]),
        effective_until=row["effective_until"],
        review_state=str(row["review_state"]),
        created_at=row["created_at"],
    )


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def _is_effective(record: CuratedQaRecord, now: datetime) -> bool:
    if record.review_state != "active":
        return False
    return record.effective_until is None or record.effective_until > now


class CuratedQaService:
    def __init__(
        self,
        repository: CuratedQaRepository,
        *,
        audit: AuditStore | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._audit = audit
        self._clock = clock or (lambda: datetime.now(UTC))

    async def create(
        self,
        tenant_id: str,
        *,
        question_pattern: str,
        answer_text: str,
        owner_id: str,
        citations: Sequence[Mapping[str, object]] = (),
        effective_until: datetime | None = None,
        actor_id: str | None = None,
    ) -> CuratedQaRecord:
        pattern = _require_text(question_pattern, "question_pattern")
        answer = _require_text(answer_text, "answer_text")
        owner = _require_text(owner_id, "owner_id")
        parsed_citations = _parse_citations(citations)
        expiry = _parse_effective_until(effective_until)
        record = CuratedQaRecord(
            qa_id=f"qa_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            question_pattern=pattern,
            answer_text=answer,
            citations=parsed_citations,
            owner_id=owner,
            effective_until=expiry,
            review_state="needs_review",
            created_at=self._clock(),
        )
        created = await self._repo.create(record)
        await self._audit_action(created, "curated_qa_created", actor_id)
        return created

    async def get(self, tenant_id: str, qa_id: str) -> CuratedQaRecord:
        record = await self._repo.get(tenant_id, qa_id)
        if record is None:
            raise CuratedQaNotFoundError(qa_id)
        return record

    async def list(
        self,
        tenant_id: str,
        *,
        review_state: str | None = None,
        active_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CuratedQaRecord]:
        if review_state is not None and review_state not in REVIEW_STATES:
            raise CuratedQaError(f"未知审核状态：{review_state}")
        if limit <= 0 or limit > 1000:
            raise CuratedQaError("limit 必须在 1..1000 之间")
        if offset < 0:
            raise CuratedQaError("offset 不得为负")
        return await self._repo.list(
            tenant_id,
            review_state=review_state,
            active_only=active_only,
            now=self._clock(),
            limit=limit,
            offset=offset,
        )

    async def update(
        self,
        tenant_id: str,
        qa_id: str,
        changes: Mapping[str, object],
        *,
        actor_id: str | None = None,
    ) -> CuratedQaRecord:
        unknown = set(changes) - _UPDATABLE_FIELDS
        if unknown:
            raise CuratedQaError(f"不支持修改字段：{sorted(unknown)}")
        if not changes:
            raise CuratedQaError("没有需要修改的字段")
        existing = await self.get(tenant_id, qa_id)
        updates: dict[str, object] = {}
        content_changed = False
        if "question_pattern" in changes:
            updates["question_pattern"] = _require_text(
                changes["question_pattern"], "question_pattern"
            )
            content_changed = True
        if "answer_text" in changes:
            updates["answer_text"] = _require_text(changes["answer_text"], "answer_text")
            content_changed = True
        if "citations" in changes:
            raw = changes["citations"]
            if not isinstance(raw, (list, tuple)):
                raise CuratedQaError("citations 必须是列表")
            updates["citations"] = _parse_citations(raw)
            content_changed = True
        if "owner_id" in changes:
            updates["owner_id"] = _require_text(changes["owner_id"], "owner_id")
        if "effective_until" in changes:
            updates["effective_until"] = _parse_effective_until(
                changes["effective_until"]
            )
        if content_changed:
            updates["review_state"] = "needs_review"
        updated = replace(existing, **cast(dict[str, Any], updates))
        saved = await self._repo.save(updated)
        if saved is None:
            raise CuratedQaNotFoundError(qa_id)
        await self._audit_action(saved, "curated_qa_updated", actor_id)
        return saved

    async def review(
        self,
        tenant_id: str,
        qa_id: str,
        review_state: str,
        *,
        actor_id: str | None = None,
    ) -> CuratedQaRecord:
        if review_state not in REVIEW_STATES:
            raise CuratedQaError(f"未知审核状态：{review_state}")
        existing = await self.get(tenant_id, qa_id)
        saved = await self._repo.save(replace(existing, review_state=review_state))
        if saved is None:
            raise CuratedQaNotFoundError(qa_id)
        await self._audit_action(saved, "curated_qa_reviewed", actor_id)
        return saved

    async def match(
        self, tenant_id: str, question: str
    ) -> CuratedQaRecord | None:
        """按问题模式查找当前有效（active 且未过期）的精选问答。"""
        if not isinstance(question, str) or not question.strip():
            return None
        return await self._repo.find_active(tenant_id, question.strip(), self._clock())

    async def _audit_action(
        self,
        record: CuratedQaRecord,
        action: str,
        actor_id: str | None,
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
                target_type="curated_qa",
                target_id=record.qa_id,
                payload={"review_state": record.review_state},
            ),
            now=self._clock(),
        )


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CuratedQaError(f"{name} 不能为空")
    return value.strip()


def _parse_citations(
    raw: Sequence[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise CuratedQaError("citations 必须是列表")
    parsed: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise CuratedQaError("citations 每一项必须是对象")
        parsed.append(dict(item))
    return tuple(parsed)


def _parse_effective_until(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CuratedQaError("effective_until 不是合法时间") from exc
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    raise CuratedQaError("effective_until 必须是时间或 null")


__all__ = [
    "REVIEW_STATES",
    "CuratedQaError",
    "CuratedQaNotFoundError",
    "CuratedQaRecord",
    "CuratedQaRepository",
    "CuratedQaService",
    "InMemoryCuratedQaRepository",
    "PostgresCuratedQaRepository",
]
