"""冲突检测报告 —— FR-08-09（P2）。

基于确定性规则发现互相矛盾的已索引文档片段：
1. 极性冲突：相似表述中一处允许/应当、另一处禁止/不得；
2. 数值冲突：去掉数字后表述相同，但数字取值不同。

规则只提示治理候选，不自动裁决；抽取文本保留原样，便于管理员核对。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env

_NEGATIVE_MARKERS = (
    "不可以",
    "不允许",
    "不得",
    "禁止",
    "严禁",
    "无权",
    "无效",
    "作废",
    "无需",
    "不必",
    "不可",
    "不包含",
    "不适用",
)
_POSITIVE_MARKERS = (
    "可以",
    "允许",
    "应当",
    "必须",
    "需要",
    "有权",
    "有效",
    "包含",
    "适用",
)
_ALL_MARKERS = tuple(sorted(_NEGATIVE_MARKERS + _POSITIVE_MARKERS, key=len, reverse=True))
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_NOISE_RE = re.compile(r"[^\w\u4e00-\u9fff◆№]+")


class ConflictDetectionError(ValueError):
    """冲突检测参数非法。"""


@dataclass(frozen=True)
class ConflictChunk:
    chunk_id: str
    doc_id: str
    title: str
    content: str

    def to_dict(self) -> dict[str, object]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "content": self.content,
        }


@dataclass(frozen=True)
class DetectedConflict:
    reason: str
    similarity: float
    left: ConflictChunk
    right: ConflictChunk

    def to_dict(self) -> dict[str, object]:
        return {
            "reason": self.reason,
            "similarity": self.similarity,
            "left": self.left.to_dict(),
            "right": self.right.to_dict(),
        }


@dataclass(frozen=True)
class ConflictReport:
    conflicts: tuple[DetectedConflict, ...]
    scanned_chunks: int
    min_similarity: float
    limit: int

    def to_dict(self) -> dict[str, object]:
        return {
            "scanned_chunks": self.scanned_chunks,
            "filters": {"min_similarity": self.min_similarity, "limit": self.limit},
            "conflicts": [conflict.to_dict() for conflict in self.conflicts],
        }


@dataclass(frozen=True)
class _Profile:
    chunk: ConflictChunk
    polarity: str
    numbers: frozenset[str]
    canonical: str
    shingles: frozenset[str]


def _profile(chunk: ConflictChunk) -> _Profile:
    text = chunk.content.strip().lower()
    has_negative = any(marker in text for marker in _NEGATIVE_MARKERS)
    has_positive = any(marker in text for marker in _POSITIVE_MARKERS)
    if has_negative and not has_positive:
        polarity = "negative"
    elif has_positive and not has_negative:
        polarity = "positive"
    else:
        polarity = "none"
    canonical = text
    for marker in _ALL_MARKERS:
        canonical = canonical.replace(marker, "◆")
    numbers = frozenset(_NUMBER_RE.findall(canonical))
    canonical = _NUMBER_RE.sub("№", canonical)
    canonical = _NOISE_RE.sub("", canonical)
    if len(canonical) < 2:
        shingles = frozenset({canonical}) if canonical else frozenset()
    else:
        shingles = frozenset(
            canonical[index : index + 2] for index in range(len(canonical) - 1)
        )
    return _Profile(
        chunk=chunk,
        polarity=polarity,
        numbers=numbers,
        canonical=canonical,
        shingles=shingles,
    )


def _similarity(left: _Profile, right: _Profile) -> float:
    if not left.shingles or not right.shingles:
        return 0.0
    if left.canonical == right.canonical:
        return 1.0
    intersection = len(left.shingles & right.shingles)
    union = len(left.shingles | right.shingles)
    return round(intersection / union, 4) if union else 0.0


def detect_conflicts(
    chunks: tuple[ConflictChunk, ...] | list[ConflictChunk],
    *,
    min_similarity: float = 0.6,
    limit: int = 20,
) -> tuple[DetectedConflict, ...]:
    """纯规则检测：返回按相似度降序排列的矛盾片段对。"""
    if not math.isfinite(min_similarity) or min_similarity <= 0 or min_similarity > 1:
        return ()
    if limit <= 0:
        return ()
    profiles = [_profile(chunk) for chunk in chunks]
    found: list[DetectedConflict] = []
    for left_index, left in enumerate(profiles):
        for right in profiles[left_index + 1 :]:
            if left.chunk.doc_id == right.chunk.doc_id:
                continue
            similarity = _similarity(left, right)
            if similarity < min_similarity:
                continue
            polarity_conflict = {left.polarity, right.polarity} == {
                "positive",
                "negative",
            }
            numeric_conflict = (
                bool(left.numbers)
                and bool(right.numbers)
                and left.numbers != right.numbers
            )
            if not polarity_conflict and not numeric_conflict:
                continue
            reasons = []
            if polarity_conflict:
                reasons.append("polarity")
            if numeric_conflict:
                reasons.append("numeric")
            found.append(
                DetectedConflict(
                    reason="+".join(reasons),
                    similarity=similarity,
                    left=left.chunk,
                    right=right.chunk,
                )
            )
    found.sort(
        key=lambda item: (
            -item.similarity,
            item.left.doc_id,
            item.left.chunk_id,
            item.right.doc_id,
            item.right.chunk_id,
        )
    )
    return tuple(found[:limit])


class ConflictRepository(Protocol):
    async def load_chunks(
        self, tenant_id: str, *, limit: int = 500
    ) -> tuple[ConflictChunk, ...]: ...


_LOAD_SQL = """
SELECT c.chunk_id, c.doc_id, d.title, c.content
FROM chunks c
JOIN documents d ON d.tenant_id = c.tenant_id AND d.doc_id = c.doc_id
WHERE c.tenant_id = $1 AND d.status = 'indexed'
ORDER BY c.doc_id, c.seq, c.chunk_id
LIMIT $2
"""


class PostgresConflictRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load_chunks(
        self, tenant_id: str, *, limit: int = 500
    ) -> tuple[ConflictChunk, ...]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LOAD_SQL, tenant_id, limit)
        finally:
            await conn.close()
        return tuple(
            ConflictChunk(
                chunk_id=str(row["chunk_id"]),
                doc_id=str(row["doc_id"]),
                title=str(row["title"]),
                content=str(row["content"]),
            )
            for row in rows
        )


class ConflictDetectionService:
    def __init__(
        self, repository: ConflictRepository, *, max_chunks: int = 500
    ) -> None:
        self._repo = repository
        self._max_chunks = max_chunks

    async def report(
        self,
        tenant_id: str,
        *,
        min_similarity: float = 0.6,
        limit: int = 20,
    ) -> ConflictReport:
        if (
            not math.isfinite(min_similarity)
            or min_similarity <= 0
            or min_similarity > 1
        ):
            raise ConflictDetectionError("min_similarity 必须在 (0, 1] 之间")
        if limit <= 0 or limit > 1000:
            raise ConflictDetectionError("limit 必须在 1..1000 之间")
        chunks = await self._repo.load_chunks(tenant_id, limit=self._max_chunks)
        conflicts = detect_conflicts(
            chunks, min_similarity=min_similarity, limit=limit
        )
        return ConflictReport(
            conflicts=conflicts,
            scanned_chunks=len(chunks),
            min_similarity=min_similarity,
            limit=limit,
        )


__all__ = [
    "ConflictChunk",
    "ConflictDetectionError",
    "ConflictDetectionService",
    "ConflictReport",
    "ConflictRepository",
    "DetectedConflict",
    "PostgresConflictRepository",
    "detect_conflicts",
]
