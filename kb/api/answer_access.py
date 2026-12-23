"""答案与引用查询（含分享权限校验）—— FR-07-01/05/08。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env
from kb.governance.settings_service import (
    ROLE_EXPERT,
    ROLE_KNOWLEDGE_ADMIN,
    ROLE_SECURITY_AUDITOR,
    ROLE_SYSTEM_ADMIN,
)

PRIVILEGED_ANSWER_ROLES = frozenset(
    {ROLE_KNOWLEDGE_ADMIN, ROLE_SYSTEM_ADMIN, ROLE_SECURITY_AUDITOR, ROLE_EXPERT}
)


class AnswerNotFound(LookupError):
    """答案不存在。"""


class PermissionDenied(PermissionError):
    """无权查看/分享该答案。"""


class AnswerAccessRepository(Protocol):
    async def load_answer(
        self, tenant_id: str, answer_id: str
    ) -> dict[str, object] | None: ...


class PostgresAnswerAccessRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load_answer(
        self, tenant_id: str, answer_id: str
    ) -> dict[str, object] | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_ANSWER_SQL, tenant_id, answer_id)
            if row is None:
                return None
            citation_rows = await conn.fetch(_CITATIONS_SQL, tenant_id, answer_id)
        finally:
            await conn.close()
        return {
            "principal_id": str(row["principal_id"]),
            "answer": {
                "answer_id": str(row["answer_id"]),
                "query_id": str(row["query_id"]),
                "text": str(row["text"]),
                "refused": bool(row["refused"]),
                "refusal_reason": (
                    None if row["refusal_reason"] is None else str(row["refusal_reason"])
                ),
                "model_name": str(row["model_name"]),
                "model_version": str(row["model_version"]),
                "latency_ms": int(row["latency_ms"]),
                "created_at": _iso(row["created_at"]),
            },
            "citations": [
                {
                    "citation_id": str(item["citation_id"]),
                    "sentence_index": int(item["sentence_index"]),
                    "chunk_id": None if item["chunk_id"] is None else str(item["chunk_id"]),
                    "doc_id": None if item["doc_id"] is None else str(item["doc_id"]),
                    "page_no": None if item["page_no"] is None else int(item["page_no"]),
                    "section_path": (
                        None if item["section_path"] is None else str(item["section_path"])
                    ),
                    "clause_no": (
                        None if item["clause_no"] is None else str(item["clause_no"])
                    ),
                    "char_start": (
                        None if item["char_start"] is None else int(item["char_start"])
                    ),
                    "char_end": None if item["char_end"] is None else int(item["char_end"]),
                    "chunk_content_hash": str(item["chunk_content_hash"]),
                    "chunk_version": str(item["chunk_version"]),
                    "doc_version": str(item["doc_version"]),
                }
                for item in citation_rows
            ],
        }


_ANSWER_SQL = """
SELECT a.answer_id, a.query_id, a.text, a.refused, a.refusal_reason,
       a.model_name, a.model_version, a.latency_ms, a.created_at,
       q.principal_id
FROM answers a
JOIN queries q ON q.tenant_id = a.tenant_id AND q.query_id = a.query_id
WHERE a.tenant_id = $1 AND a.answer_id = $2
"""
_CITATIONS_SQL = """
SELECT citation_id, sentence_index, chunk_id, doc_id, page_no, section_path,
       clause_no, char_start, char_end, chunk_content_hash, chunk_version, doc_version
FROM citations WHERE tenant_id = $1 AND answer_id = $2
ORDER BY sentence_index, citation_id
"""


def _iso(value: object) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


class AnswerAccessService:
    def __init__(
        self,
        repository: AnswerAccessRepository,
        *,
        privileged_roles: frozenset[str] = PRIVILEGED_ANSWER_ROLES,
    ) -> None:
        self._repo = repository
        self._privileged = privileged_roles

    async def get(
        self,
        tenant_id: str,
        answer_id: str,
        principal_id: str,
        *,
        roles: Sequence[str] = (),
    ) -> dict[str, object]:
        data = await self._repo.load_answer(tenant_id, answer_id)
        if data is None:
            raise AnswerNotFound(answer_id)
        owner = str(data.get("principal_id", ""))
        if owner != principal_id and not any(role in self._privileged for role in roles):
            raise PermissionDenied("仅答案提问人或管理员可查看/分享该答案")
        return {
            "answer": data.get("answer", {}),
            "citations": data.get("citations", []),
        }


__all__ = [
    "PRIVILEGED_ANSWER_ROLES",
    "AnswerAccessRepository",
    "AnswerAccessService",
    "AnswerNotFound",
    "PermissionDenied",
    "PostgresAnswerAccessRepository",
]
