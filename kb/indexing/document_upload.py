"""手动上传文档（FR-01-07）—— 管理员兜底接入方式。

当前仅支持文本类文件（.txt / .md / .markdown），复用现有解析、规范化、
切分与索引流水线；非文本格式显式报错，不静默丢弃。

硬约束：
- 必须绑定已存在的知识源，且知识源登记了授权依据（FR-14-05 / I-8）；
- 文档受众默认 `internal_only`（I-8），由流水线固定写入；
- chunk 仍记录 char_start / char_end 与 content_hash / version（I-7）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath

from kb.audit.writer import AuditStore
from kb.database import dsn_from_env
from kb.indexing.embedding import Embedder
from kb.indexing.ids import document_id as make_document_id
from kb.indexing.pipeline import IndexingPipeline
from kb.indexing.raw_store import RawObjectStore
from kb.indexing.store import DocumentStore, PostgresDocumentStore
from kb.indexing.vector_index import VectorIndexer
from kb.indexing.vector_store import VectorStore
from kb.ingestion.contract import AclEntry, AclSet, DocumentRef
from kb.ingestion.local_folder import FolderEntry, LocalFolderConnector
from kb.ingestion.source_authorization import (
    PostgresSourceAuthorizationChecker,
    SourceAuthorizationChecker,
    SourceUnauthorizedError,
)
from kb.ingestion.source_registry import PostgresSourceRegistry
from kb.retrieval.cache import QueryCache

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
_SUPPORTED_SUFFIX_MIME = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}


class DocumentUploadError(ValueError):
    """上传请求非法或索引失败。"""


@dataclass(frozen=True)
class UploadResult:
    doc_id: str
    status: str
    created: bool
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "doc_id": self.doc_id,
            "status": self.status,
            "created": self.created,
            "error": self.error,
        }


class _UploadFolderSource:
    """把单个上传文件包装成连接器可读取的最小 FolderSource。"""

    def __init__(self, source_id: str, entry: FolderEntry) -> None:
        self._source_id = source_id
        self._entry = entry

    @property
    def source_id(self) -> str:
        return self._source_id

    def now(self) -> datetime:
        return datetime.now(UTC)

    def entries(self) -> tuple[FolderEntry, ...]:
        return (self._entry,)


def _normalize_filename(filename: str) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise DocumentUploadError("文件名不能为空")
    if "\x00" in filename:
        raise DocumentUploadError("文件名非法")
    name = PurePosixPath(filename.replace("\\", "/")).name.strip()
    if not name or name in {".", ".."}:
        raise DocumentUploadError("文件名非法")
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in _SUPPORTED_SUFFIX_MIME:
        raise DocumentUploadError("当前手动上传仅支持 .txt / .md / .markdown 文本文件")
    return name


class DocumentUploadService:
    def __init__(
        self,
        dsn: str | None = None,
        *,
        vector_store: VectorStore | None = None,
        embedder: Embedder | None = None,
        collection: str = "kb_chunks",
        store: DocumentStore | None = None,
        authorization: SourceAuthorizationChecker | None = None,
        registry: PostgresSourceRegistry | None = None,
        raw_store: RawObjectStore | None = None,
        audit: AuditStore | None = None,
        query_cache: QueryCache | None = None,
    ) -> None:
        resolved_dsn = dsn or dsn_from_env()
        self._store = store or PostgresDocumentStore(resolved_dsn)
        self._registry = registry or PostgresSourceRegistry(resolved_dsn)
        self._authorization = authorization or PostgresSourceAuthorizationChecker(resolved_dsn)
        self._vector_store = vector_store
        self._embedder = embedder
        self._collection = collection
        self._raw_store = raw_store
        self._audit = audit
        self._query_cache = query_cache

    async def upload_document(
        self,
        tenant_id: str,
        source_id: str,
        filename: str,
        content: str,
        *,
        mime_type: str | None = None,
    ) -> UploadResult:
        name = _normalize_filename(filename)
        if not isinstance(content, str):
            raise DocumentUploadError("文件内容必须是 UTF-8 文本")
        data = content.encode("utf-8")
        if len(data) > MAX_UPLOAD_BYTES:
            raise DocumentUploadError(
                f"文件过大，手动上传上限 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"
            )
        if not data.strip():
            raise DocumentUploadError("文件内容为空")
        source = await self._registry.get(tenant_id, source_id)
        if source is None:
            raise DocumentUploadError(f"知识源不存在：{source_id}")
        suffix = PurePosixPath(name).suffix.lower()
        resolved_mime = mime_type or _SUPPORTED_SUFFIX_MIME[suffix]
        now = datetime.now(UTC)
        entry = FolderEntry(
            external_id=name,
            name=name,
            container_id=None,
            version=str(int(now.timestamp() * 1000)),
            updated_at=now,
            size_bytes=len(data),
            mime_type=resolved_mime,
            content=data,
            acl=AclSet(
                entries=(
                    AclEntry(
                        principal_type="everyone",
                        principal_id="*",
                        effect="allow",
                        permission="read",
                        scope_level="source",
                    ),
                ),
                inherited_from=None,
                inheritance_broken=False,
                fetched_at=now,
            ),
        )
        connector = LocalFolderConnector(_UploadFolderSource(source_id, entry))
        vector_indexer = (
            VectorIndexer(
                self._embedder,
                self._vector_store,
                collection=self._collection,
            )
            if self._embedder is not None and self._vector_store is not None
            else None
        )
        pipeline = IndexingPipeline(
            connector,
            self._store,
            tenant_id=tenant_id,
            source_id=source_id,
            vector_indexer=vector_indexer,
            raw_store=self._raw_store,
            authorization=self._authorization,
            audit=self._audit,
        )
        ref = DocumentRef(
            external_id=name,
            path=name,
            version=entry.version,
            updated_at=now,
            size_bytes=len(data),
            container_id=None,
        )
        try:
            outcome = await pipeline.index_ref(ref)
        except SourceUnauthorizedError as exc:
            raise DocumentUploadError(str(exc)) from exc
        doc_id = make_document_id(source_id, name)
        if outcome.status == "indexed":
            # 新增/编辑文档后旧查询缓存可能缺少新 chunk 或保留旧排序，整租户清空最稳妥。
            if self._query_cache is not None:
                await self._query_cache.clear(tenant_id)
            return UploadResult(doc_id=doc_id, status="indexed", created=outcome.created)
        if outcome.status == "skipped_unchanged":
            return UploadResult(doc_id=doc_id, status="skipped_unchanged", created=False)
        if outcome.status == "suppressed":
            raise DocumentUploadError("文档命中抑制清单，未入库")
        raise DocumentUploadError(outcome.error or "索引失败")


__all__ = [
    "MAX_UPLOAD_BYTES",
    "DocumentUploadError",
    "DocumentUploadService",
    "UploadResult",
]
