"""管理面文档管理与屏蔽 —— FR-08-02 / FR-08-03。

屏蔽（下架）把 `documents.status` 置为 `taken_down`，并同步清理向量库与检索缓存，
使文档在任一检索路径（词法 SQL 过滤 status='indexed'、向量库删除、缓存定点失效）立即不可见。
"""

from __future__ import annotations

from dataclasses import dataclass

import asyncpg

from kb.database import dsn_from_env
from kb.indexing.document_rerun import SingleDocumentRerunner
from kb.indexing.vector_store import VectorStore
from kb.retrieval.cache import QueryCache


class DocumentNotFoundError(LookupError):
    """文档不存在。"""


class RerunUnavailableError(RuntimeError):
    """未装配单篇重跑器。"""


class RerunFailedError(RuntimeError):
    """单篇重跑失败。"""


@dataclass(frozen=True)
class ChunkDetail:
    chunk_id: str
    seq: int
    content: str
    content_hash: str
    version: int
    char_start: int
    char_end: int
    page_no: int | None
    section_path: str | None
    clause_no: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "chunk_id": self.chunk_id,
            "seq": self.seq,
            "content": self.content,
            "content_hash": self.content_hash,
            "version": self.version,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "page_no": self.page_no,
            "section_path": self.section_path,
            "clause_no": self.clause_no,
        }


@dataclass(frozen=True)
class DocumentSummary:
    doc_id: str
    tenant_id: str
    source_id: str
    external_id: str
    title: str
    status: str
    audience: str
    doc_type: str | None
    department: str | None
    version: str
    chunk_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "doc_id": self.doc_id,
            "tenant_id": self.tenant_id,
            "source_id": self.source_id,
            "external_id": self.external_id,
            "title": self.title,
            "status": self.status,
            "audience": self.audience,
            "doc_type": self.doc_type,
            "department": self.department,
            "version": self.version,
            "chunk_count": self.chunk_count,
        }


@dataclass(frozen=True)
class DocumentDetail:
    summary: DocumentSummary
    chunks: tuple[ChunkDetail, ...]

    def to_dict(self) -> dict[str, object]:
        data = self.summary.to_dict()
        data["chunks"] = [chunk.to_dict() for chunk in self.chunks]
        return data


@dataclass(frozen=True)
class DocumentRerunResult:
    document: DocumentSummary
    reindex_status: str
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "document": self.document.to_dict(),
            "rerun": {"status": self.reindex_status, "error": self.error},
        }


_DOC_COLUMNS = """
d.doc_id, d.tenant_id, d.source_id, d.external_id, d.title, d.status,
d.audience, d.doc_type, d.department, d.version,
(SELECT count(*) FROM chunks c WHERE c.tenant_id = d.tenant_id AND c.doc_id = d.doc_id)
    AS chunk_count
"""
_LIST_SQL = f"""
SELECT {_DOC_COLUMNS}
FROM documents d
WHERE d.tenant_id = $1
  AND ($2::text IS NULL OR d.source_id = $2)
  AND ($3::text IS NULL OR d.status = $3)
ORDER BY d.doc_id
LIMIT $4 OFFSET $5
"""  # noqa: S608 - 列清单为静态常量，无外部输入拼接
_GET_SQL = f"""
SELECT {_DOC_COLUMNS}
FROM documents d
WHERE d.tenant_id = $1 AND d.doc_id = $2
"""  # noqa: S608 - 列清单为静态常量，无外部输入拼接
_CHUNKS_SQL = """
SELECT chunk_id, seq, content, content_hash, version, char_start, char_end,
       page_no, section_path, clause_no
FROM chunks
WHERE tenant_id = $1 AND doc_id = $2
ORDER BY seq, chunk_id
"""
_TAKEDOWN_SQL = """
UPDATE documents SET status = 'taken_down'
WHERE tenant_id = $1 AND doc_id = $2
RETURNING doc_id
"""
_SOURCE_DOC_IDS_SQL = """
SELECT doc_id FROM documents WHERE tenant_id = $1 AND source_id = $2 ORDER BY doc_id
"""


class DocumentAdminService:
    def __init__(
        self,
        dsn: str | None = None,
        *,
        vector_store: VectorStore | None = None,
        query_cache: QueryCache | None = None,
        rerunner: SingleDocumentRerunner | None = None,
        collection: str = "kb_chunks",
    ) -> None:
        self._dsn = dsn or dsn_from_env()
        self._vector_store = vector_store
        self._query_cache = query_cache
        self._rerunner = rerunner
        self._collection = collection

    async def list_documents(
        self,
        tenant_id: str,
        *,
        source_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DocumentSummary]:
        if limit <= 0 or limit > 1000:
            raise ValueError("limit 必须在 1..1000 之间")
        if offset < 0:
            raise ValueError("offset 不得为负")
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_SQL, tenant_id, source_id, status, limit, offset)
        finally:
            await conn.close()
        return [_to_summary(row) for row in rows]

    async def get_document(self, tenant_id: str, doc_id: str) -> DocumentDetail | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, doc_id)
            if row is None:
                return None
            chunk_rows = await conn.fetch(_CHUNKS_SQL, tenant_id, doc_id)
        finally:
            await conn.close()
        return DocumentDetail(
            summary=_to_summary(row),
            chunks=tuple(_to_chunk(chunk_row) for chunk_row in chunk_rows),
        )

    async def takedown_document(self, tenant_id: str, doc_id: str) -> DocumentSummary:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, doc_id)
            if row is None:
                raise DocumentNotFoundError(doc_id)
            chunk_rows = await conn.fetch(
                "SELECT chunk_id FROM chunks WHERE tenant_id = $1 AND doc_id = $2",
                tenant_id,
                doc_id,
            )
            await conn.execute(_TAKEDOWN_SQL, tenant_id, doc_id)
        finally:
            await conn.close()
        await self._purge_retrieval(tenant_id, doc_id, [str(r["chunk_id"]) for r in chunk_rows])
        summary = _to_summary(row)
        return DocumentSummary(
            doc_id=summary.doc_id,
            tenant_id=summary.tenant_id,
            source_id=summary.source_id,
            external_id=summary.external_id,
            title=summary.title,
            status="taken_down",
            audience=summary.audience,
            doc_type=summary.doc_type,
            department=summary.department,
            version=summary.version,
            chunk_count=summary.chunk_count,
        )

    async def takedown_source(self, tenant_id: str, source_id: str) -> list[DocumentSummary]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_SOURCE_DOC_IDS_SQL, tenant_id, source_id)
        finally:
            await conn.close()
        return [await self.takedown_document(tenant_id, str(row["doc_id"])) for row in rows]

    async def rerun_document(self, tenant_id: str, doc_id: str) -> DocumentRerunResult:
        """FR-08-02：重新从连接器拉取原文并重跑解析/切分/索引。"""
        if self._rerunner is None:
            raise RerunUnavailableError(doc_id)
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, doc_id)
            if row is None:
                raise DocumentNotFoundError(doc_id)
            chunk_rows = await conn.fetch(
                "SELECT chunk_id FROM chunks WHERE tenant_id = $1 AND doc_id = $2",
                tenant_id,
                doc_id,
            )
        finally:
            await conn.close()
        outcome = await self._rerunner.rerun_document(
            tenant_id, str(row["source_id"]), str(row["external_id"])
        )
        if outcome.status == "failed":
            raise RerunFailedError(outcome.error or "rerun_failed")
        if self._query_cache is not None:
            for chunk_row in chunk_rows:
                await self._query_cache.invalidate_chunk(tenant_id, str(chunk_row["chunk_id"]))
        detail = await self.get_document(tenant_id, doc_id)
        if detail is None:
            raise DocumentNotFoundError(doc_id)
        return DocumentRerunResult(
            document=detail.summary,
            reindex_status=outcome.status,
            error=outcome.error,
        )

    async def _purge_retrieval(self, tenant_id: str, doc_id: str, chunk_ids: list[str]) -> None:
        if self._vector_store is not None:
            await self._vector_store.delete_document(
                self._collection, tenant_id=tenant_id, doc_id=doc_id
            )
        if self._query_cache is not None:
            for chunk_id in chunk_ids:
                await self._query_cache.invalidate_chunk(tenant_id, chunk_id)


def _to_summary(row: asyncpg.Record) -> DocumentSummary:
    return DocumentSummary(
        doc_id=str(row["doc_id"]),
        tenant_id=str(row["tenant_id"]),
        source_id=str(row["source_id"]),
        external_id=str(row["external_id"]),
        title=str(row["title"]),
        status=str(row["status"]),
        audience=str(row["audience"]),
        doc_type=_opt_str(row["doc_type"]),
        department=_opt_str(row["department"]),
        version=str(row["version"]),
        chunk_count=int(str(row["chunk_count"])),
    )


def _to_chunk(row: asyncpg.Record) -> ChunkDetail:
    return ChunkDetail(
        chunk_id=str(row["chunk_id"]),
        seq=int(str(row["seq"])),
        content=str(row["content"]),
        content_hash=str(row["content_hash"]),
        version=int(str(row["version"])),
        char_start=int(str(row["char_start"])),
        char_end=int(str(row["char_end"])),
        page_no=_opt_int(row["page_no"]),
        section_path=_opt_str(row["section_path"]),
        clause_no=_opt_str(row["clause_no"]),
    )


def _opt_str(value: object) -> str | None:
    return None if value is None else str(value)


def _opt_int(value: object) -> int | None:
    return None if value is None else int(str(value))


__all__ = [
    "ChunkDetail",
    "DocumentAdminService",
    "DocumentDetail",
    "DocumentNotFoundError",
    "DocumentRerunResult",
    "DocumentSummary",
    "RerunFailedError",
    "RerunUnavailableError",
]
