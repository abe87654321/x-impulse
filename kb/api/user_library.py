"""服务端历史与收藏 —— FR-07-08。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.api.answer_access import PRIVILEGED_ANSWER_ROLES
from kb.database import dsn_from_env
from kb.governance.settings_service import SettingsWriteDenied


class UserLibraryError(ValueError):
    """历史/收藏请求非法。"""


class UserLibraryNotFound(LookupError):
    """收藏不存在。"""


@dataclass(frozen=True)
class FavoriteRecord:
    tenant_id: str
    principal_id: str
    answer_id: str
    created_at: datetime
    query_id: str | None = None
    answer_text: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "tenant_id": self.tenant_id,
            "principal_id": self.principal_id,
            "answer_id": self.answer_id,
            "query_id": self.query_id,
            "answer_text": self.answer_text,
            "created_at": self.created_at.isoformat(),
        }


class UserLibraryRepository(Protocol):
    async def load_answer(self, tenant_id: str, answer_id: str) -> dict[str, object] | None: ...

    async def add_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str, created_at: datetime
    ) -> FavoriteRecord: ...

    async def list_favorites(
        self, tenant_id: str, principal_id: str
    ) -> list[FavoriteRecord]: ...

    async def remove_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str
    ) -> bool: ...

    async def history(
        self, tenant_id: str, principal_id: str, *, limit: int
    ) -> list[dict[str, object]]: ...


class InMemoryUserLibraryRepository:
    def __init__(self) -> None:
        self._answers: dict[tuple[str, str], dict[str, object]] = {}
        self._favorites: dict[tuple[str, str, str], FavoriteRecord] = {}
        self._history: dict[tuple[str, str], list[dict[str, object]]] = {}

    def add_answer(
        self,
        tenant_id: str,
        answer_id: str,
        *,
        owner: str,
        answer_text: str,
        query_id: str,
    ) -> None:
        self._answers[(tenant_id, answer_id)] = {
            "owner": owner,
            "query_id": query_id,
            "answer_text": answer_text,
        }

    def add_history(
        self, tenant_id: str, principal_id: str, item: dict[str, object]
    ) -> None:
        self._history.setdefault((tenant_id, principal_id), []).append(item)

    async def load_answer(self, tenant_id: str, answer_id: str) -> dict[str, object] | None:
        return self._answers.get((tenant_id, answer_id))

    async def add_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str, created_at: datetime
    ) -> FavoriteRecord:
        answer = self._answers.get((tenant_id, answer_id), {})
        record = FavoriteRecord(
            tenant_id=tenant_id,
            principal_id=principal_id,
            answer_id=answer_id,
            created_at=created_at,
            query_id=None if answer.get("query_id") is None else str(answer["query_id"]),
            answer_text=(
                None if answer.get("answer_text") is None else str(answer["answer_text"])
            ),
        )
        self._favorites[(tenant_id, principal_id, answer_id)] = record
        return record

    async def list_favorites(
        self, tenant_id: str, principal_id: str
    ) -> list[FavoriteRecord]:
        items = [
            item
            for key, item in self._favorites.items()
            if key[0] == tenant_id and key[1] == principal_id
        ]
        items.sort(key=lambda item: (item.created_at, item.answer_id), reverse=True)
        return items

    async def remove_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str
    ) -> bool:
        return (
            self._favorites.pop((tenant_id, principal_id, answer_id), None) is not None
        )

    async def history(
        self, tenant_id: str, principal_id: str, *, limit: int
    ) -> list[dict[str, object]]:
        return list(self._history.get((tenant_id, principal_id), []))[:limit]


_ANSWER_SQL = """
SELECT q.principal_id AS owner, a.answer_id, a.query_id, a.text AS answer_text
FROM answers a
JOIN queries q ON q.tenant_id = a.tenant_id AND q.query_id = a.query_id
WHERE a.tenant_id = $1 AND a.answer_id = $2
"""
_ADD_FAVORITE_SQL = """
INSERT INTO user_favorites (tenant_id, principal_id, answer_id, created_at)
VALUES ($1, $2, $3, $4)
ON CONFLICT (tenant_id, principal_id, answer_id) DO UPDATE
SET created_at = user_favorites.created_at
RETURNING tenant_id, principal_id, answer_id, created_at
"""
_LIST_FAVORITES_SQL = """
SELECT f.tenant_id, f.principal_id, f.answer_id, f.created_at,
       a.query_id, a.text AS answer_text
FROM user_favorites f
JOIN answers a ON a.tenant_id = f.tenant_id AND a.answer_id = f.answer_id
WHERE f.tenant_id = $1 AND f.principal_id = $2
ORDER BY f.created_at DESC, f.answer_id DESC
"""
_REMOVE_FAVORITE_SQL = """
DELETE FROM user_favorites
WHERE tenant_id = $1 AND principal_id = $2 AND answer_id = $3
RETURNING answer_id
"""
_HISTORY_SQL = """
SELECT q.query_id, q.raw_text, q.created_at, a.answer_id, a.text AS answer_text,
       a.refused
FROM queries q
LEFT JOIN LATERAL (
    SELECT a.answer_id, a.text, a.refused
    FROM answers a
    WHERE a.tenant_id = q.tenant_id AND a.query_id = q.query_id
    ORDER BY a.created_at DESC, a.answer_id DESC
    LIMIT 1
) a ON true
WHERE q.tenant_id = $1 AND q.principal_id = $2
ORDER BY q.created_at DESC, q.query_id DESC
LIMIT $3
"""


class PostgresUserLibraryRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load_answer(self, tenant_id: str, answer_id: str) -> dict[str, object] | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_ANSWER_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        if row is None:
            return None
        return {
            "owner": str(row["owner"]),
            "query_id": str(row["query_id"]),
            "answer_text": str(row["answer_text"]),
        }

    async def add_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str, created_at: datetime
    ) -> FavoriteRecord:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _ADD_FAVORITE_SQL, tenant_id, principal_id, answer_id, created_at
            )
            answer = await conn.fetchrow(_ANSWER_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        return FavoriteRecord(
            tenant_id=str(row["tenant_id"]),
            principal_id=str(row["principal_id"]),
            answer_id=str(row["answer_id"]),
            created_at=row["created_at"],
            query_id=None if answer is None else str(answer["query_id"]),
            answer_text=None if answer is None else str(answer["answer_text"]),
        )

    async def list_favorites(
        self, tenant_id: str, principal_id: str
    ) -> list[FavoriteRecord]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_FAVORITES_SQL, tenant_id, principal_id)
        finally:
            await conn.close()
        return [
            FavoriteRecord(
                tenant_id=str(row["tenant_id"]),
                principal_id=str(row["principal_id"]),
                answer_id=str(row["answer_id"]),
                created_at=row["created_at"],
                query_id=None if row["query_id"] is None else str(row["query_id"]),
                answer_text=(
                    None if row["answer_text"] is None else str(row["answer_text"])
                ),
            )
            for row in rows
        ]

    async def remove_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str
    ) -> bool:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _REMOVE_FAVORITE_SQL, tenant_id, principal_id, answer_id
            )
        finally:
            await conn.close()
        return row is not None

    async def history(
        self, tenant_id: str, principal_id: str, *, limit: int
    ) -> list[dict[str, object]]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_HISTORY_SQL, tenant_id, principal_id, limit)
        finally:
            await conn.close()
        return [
            {
                "query_id": str(row["query_id"]),
                "raw_text": None if row["raw_text"] is None else str(row["raw_text"]),
                "answer_id": None if row["answer_id"] is None else str(row["answer_id"]),
                "answer_text": (
                    None if row["answer_text"] is None else str(row["answer_text"])
                ),
                "refused": False if row["refused"] is None else bool(row["refused"]),
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]


class UserLibraryService:
    def __init__(
        self,
        repository: UserLibraryRepository,
        *,
        privileged_roles: frozenset[str] = PRIVILEGED_ANSWER_ROLES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._privileged = privileged_roles
        self._clock = clock or (lambda: datetime.now(UTC))

    async def add_favorite(
        self,
        tenant_id: str,
        principal_id: str,
        answer_id: str,
        *,
        roles: Sequence[str] = (),
    ) -> FavoriteRecord:
        if not answer_id:
            raise UserLibraryError("缺少 answer_id")
        answer = await self._repo.load_answer(tenant_id, answer_id)
        if answer is None:
            raise UserLibraryNotFound(answer_id)
        owner = str(answer.get("owner", ""))
        if owner != principal_id and not any(r in self._privileged for r in roles):
            raise SettingsWriteDenied("仅答案提问人可收藏该答案")
        return await self._repo.add_favorite(
            tenant_id, principal_id, answer_id, self._clock()
        )

    async def list_favorites(
        self, tenant_id: str, principal_id: str
    ) -> list[FavoriteRecord]:
        return await self._repo.list_favorites(tenant_id, principal_id)

    async def remove_favorite(
        self, tenant_id: str, principal_id: str, answer_id: str
    ) -> bool:
        return await self._repo.remove_favorite(tenant_id, principal_id, answer_id)

    async def history(
        self, tenant_id: str, principal_id: str, *, limit: int = 50
    ) -> list[dict[str, object]]:
        if limit <= 0 or limit > 500:
            raise UserLibraryError("limit 必须在 1..500 之间")
        return await self._repo.history(tenant_id, principal_id, limit=limit)


__all__ = [
    "FavoriteRecord",
    "InMemoryUserLibraryRepository",
    "PostgresUserLibraryRepository",
    "UserLibraryError",
    "UserLibraryNotFound",
    "UserLibraryRepository",
    "UserLibraryService",
]
