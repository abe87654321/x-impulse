"""模型行为可解释 —— FR-14-09。

给定 answer_id 回放完整生成依据：问题（原文仅留存时可见，否则仅哈希/长度）→
答案与模型/耗时 → 引用证据快照（chunk_content_hash/version/doc_version）→
相关审计事件。复用既有 answers / queries / citations / audit_log，不改表结构。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env


class AnswerNotFoundError(LookupError):
    """答案不存在。"""


@dataclass(frozen=True)
class AnswerExplanation:
    answer_id: str
    tenant_id: str
    query_id: str
    answer: dict[str, object]
    query: dict[str, object]
    citations: tuple[dict[str, object], ...]
    audit_events: tuple[dict[str, object], ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "answer_id": self.answer_id,
            "tenant_id": self.tenant_id,
            "query_id": self.query_id,
            "answer": dict(self.answer),
            "query": dict(self.query),
            "citations": [dict(item) for item in self.citations],
            "audit_events": [dict(item) for item in self.audit_events],
        }


class AnswerExplainRepository(Protocol):
    async def load(self, tenant_id: str, answer_id: str) -> AnswerExplanation | None: ...


_ANSWER_SQL = """
SELECT a.answer_id, a.tenant_id, a.query_id, a.text, a.refused, a.refusal_reason,
       a.model_name, a.model_version, a.latency_ms, a.ttft_ms, a.created_at,
       q.session_id, q.principal_id, q.actor_id, q.assurance_level, q.channel,
       q.raw_text, q.text_hash, q.text_length, q.lang, q.intent_class,
       q.rewritten_text, q.created_at AS query_created_at
FROM answers a
JOIN queries q ON q.tenant_id = a.tenant_id AND q.query_id = a.query_id
WHERE a.tenant_id = $1 AND a.answer_id = $2
"""

_CITATIONS_SQL = """
SELECT citation_id, sentence_index, chunk_id, doc_id, page_no, section_path,
       clause_no, char_start, char_end, chunk_content_hash, chunk_version,
       doc_version, target_type, created_at
FROM citations
WHERE tenant_id = $1 AND answer_id = $2
ORDER BY sentence_index, citation_id
"""

_AUDIT_SQL = """
SELECT ts, category, action, principal_id, actor_id, target_type, target_id, payload
FROM audit_log
WHERE tenant_id = $1
  AND (target_id = $2 OR target_id = $3 OR payload ->> 'query_id' = $3)
ORDER BY log_id DESC
LIMIT 100
"""


def _iso(value: object) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def _payload(value: object) -> dict[str, object]:
    if isinstance(value, str):
        loaded = json.loads(value)
        return dict(loaded) if isinstance(loaded, dict) else {}
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    return {}


class PostgresAnswerExplainRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load(self, tenant_id: str, answer_id: str) -> AnswerExplanation | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_ANSWER_SQL, tenant_id, answer_id)
            if row is None:
                return None
            citation_rows = await conn.fetch(_CITATIONS_SQL, tenant_id, answer_id)
            audit_rows = await conn.fetch(_AUDIT_SQL, tenant_id, answer_id, str(row["query_id"]))
        finally:
            await conn.close()
        answer = {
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
            "ttft_ms": None if row["ttft_ms"] is None else int(row["ttft_ms"]),
            "created_at": _iso(row["created_at"]),
        }
        query: dict[str, object] = {
            "query_id": str(row["query_id"]),
            "session_id": str(row["session_id"]),
            "principal_id": str(row["principal_id"]),
            "actor_id": None if row["actor_id"] is None else str(row["actor_id"]),
            "assurance_level": (
                None if row["assurance_level"] is None else str(row["assurance_level"])
            ),
            "channel": str(row["channel"]),
            "raw_text": None if row["raw_text"] is None else str(row["raw_text"]),
            "text_hash": str(row["text_hash"]),
            "text_length": int(row["text_length"]),
            "lang": None if row["lang"] is None else str(row["lang"]),
            "intent_class": None if row["intent_class"] is None else str(row["intent_class"]),
            "rewritten_text": (
                None if row["rewritten_text"] is None else str(row["rewritten_text"])
            ),
            "created_at": _iso(row["query_created_at"]),
        }
        citations: tuple[dict[str, object], ...] = tuple(
            {
                "citation_id": str(item["citation_id"]),
                "sentence_index": int(item["sentence_index"]),
                "chunk_id": None if item["chunk_id"] is None else str(item["chunk_id"]),
                "doc_id": None if item["doc_id"] is None else str(item["doc_id"]),
                "page_no": None if item["page_no"] is None else int(item["page_no"]),
                "section_path": (
                    None if item["section_path"] is None else str(item["section_path"])
                ),
                "clause_no": None if item["clause_no"] is None else str(item["clause_no"]),
                "char_start": (
                    None if item["char_start"] is None else int(item["char_start"])
                ),
                "char_end": None if item["char_end"] is None else int(item["char_end"]),
                "chunk_content_hash": str(item["chunk_content_hash"]),
                "chunk_version": str(item["chunk_version"]),
                "doc_version": str(item["doc_version"]),
                "target_type": str(item["target_type"]),
                "created_at": _iso(item["created_at"]),
            }
            for item in citation_rows
        )
        audit_events: tuple[dict[str, object], ...] = tuple(
            {
                "ts": _iso(item["ts"]),
                "category": str(item["category"]),
                "action": str(item["action"]),
                "principal_id": (
                    None if item["principal_id"] is None else str(item["principal_id"])
                ),
                "actor_id": None if item["actor_id"] is None else str(item["actor_id"]),
                "target_type": (
                    None if item["target_type"] is None else str(item["target_type"])
                ),
                "target_id": None if item["target_id"] is None else str(item["target_id"]),
                "payload": _payload(item["payload"]),
            }
            for item in audit_rows
        )
        return AnswerExplanation(
            answer_id=answer_id,
            tenant_id=tenant_id,
            query_id=str(row["query_id"]),
            answer=answer,
            query=query,
            citations=citations,
            audit_events=audit_events,
        )


class AnswerExplainService:
    def __init__(self, repository: AnswerExplainRepository) -> None:
        self._repo = repository

    async def explain(self, tenant_id: str, answer_id: str) -> AnswerExplanation:
        if not isinstance(answer_id, str) or not answer_id.strip():
            raise AnswerNotFoundError(answer_id)
        explanation = await self._repo.load(tenant_id, answer_id.strip())
        if explanation is None:
            raise AnswerNotFoundError(answer_id)
        return explanation


__all__ = [
    "AnswerExplainRepository",
    "AnswerExplainService",
    "AnswerExplanation",
    "AnswerNotFoundError",
    "PostgresAnswerExplainRepository",
]
