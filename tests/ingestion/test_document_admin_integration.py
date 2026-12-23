"""FR-08-02/08-03 文档管理：浏览、查看 chunk、文档/知识源屏蔽后即时从检索移除。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kb.database import Database
from kb.identity.permissions import FULL_SCOPE, DelegationContext, Principal
from kb.indexing.document_admin import DocumentAdminService, DocumentNotFoundError
from kb.indexing.embedding import HashingEmbedder
from kb.indexing.pipeline import IndexingPipeline
from kb.indexing.vector_store import InMemoryVectorStore
from kb.parsing.chunking import ChunkingConfig
from kb.retrieval.cache import InMemoryQueryCache
from kb.retrieval.models import RetrievalConfig
from kb.retrieval.pg_adapters import HybridRetrievalService
from tests.indexing.fakes import FakeConnector, FakeDoc

pytestmark = pytest.mark.integration

TENANT = "t_docs_it"
SOURCE = "src_docs_it"
COLLECTION = "docs_it"


def _ctx() -> DelegationContext:
    now = datetime.now(UTC)
    return DelegationContext(
        principal=Principal("user", "alice"),
        actor=None,
        scope=FULL_SCOPE,
        assurance_level="L2",
        expires_at=now + timedelta(hours=1),
        evidence={},
    )


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM chunk_vectors WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM chunks WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM documents WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM acl_entries WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sources WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'docs')", TENANT
    )
    db.execute(
        """
        INSERT INTO sources (source_id, tenant_id, source_type, display_name)
        VALUES ($1, $2, 'upload', 'docs')
        """,
        SOURCE,
        TENANT,
    )


def _index(vectors: InMemoryVectorStore) -> None:
    embedder = HashingEmbedder(dimension=32)
    pipeline = IndexingPipeline(
        FakeConnector([FakeDoc("doc-1", "量子咖啡机的报销标准与流程。")]),
        _pg_store(),
        tenant_id=TENANT,
        source_id=SOURCE,
        chunking=ChunkingConfig(
            target_tokens=20, max_tokens=40, min_tokens=5, overlap_ratio=0.0
        ),
        vector_indexer=_vector_indexer(embedder, vectors),
    )
    asyncio.run(pipeline.run())


def _pg_store():
    from kb.indexing.store import PostgresDocumentStore

    return PostgresDocumentStore()


def _vector_indexer(embedder, vectors):  # noqa: ANN001, ANN202
    from kb.indexing.vector_index import VectorIndexer

    return VectorIndexer(
        embedder, vectors, collection=COLLECTION, vector_store_name="memory"
    )


def test_document_admin_lists_documents_and_views_chunks():
    _cleanup()
    _seed()
    try:
        vectors = InMemoryVectorStore()
        _index(vectors)
        admin = DocumentAdminService()

        docs = asyncio.run(admin.list_documents(TENANT))
        assert len(docs) == 1
        assert docs[0].source_id == SOURCE
        assert docs[0].title
        assert docs[0].chunk_count >= 1
        assert asyncio.run(admin.list_documents("other")) == []

        detail = asyncio.run(admin.get_document(TENANT, docs[0].doc_id))
        assert detail is not None
        assert detail.doc_id == docs[0].doc_id
        assert detail.chunks
        assert detail.chunks[0].content
        assert detail.chunks[0].char_end >= detail.chunks[0].char_start

        assert asyncio.run(admin.get_document(TENANT, "doc_missing")) is None
        with pytest.raises(DocumentNotFoundError):
            asyncio.run(admin.takedown_document(TENANT, "doc_missing"))
    finally:
        _cleanup()


def test_takedown_removes_document_from_retrieval_immediately():
    _cleanup()
    _seed()
    try:
        vectors = InMemoryVectorStore()
        _index(vectors)
        cache = InMemoryQueryCache()
        retrieval = HybridRetrievalService(
            Database(),
            vectors,
            HashingEmbedder(dimension=32),
            tenant_id=TENANT,
            collection=COLLECTION,
            config=RetrievalConfig(
                audience_allowlist=frozenset({"internal_only", "customer_safe"})
            ),
            cache=cache,
        )
        assert asyncio.run(retrieval.retrieve(_ctx(), "量子咖啡机", k=10))

        doc_id = asyncio.run(DocumentAdminService().list_documents(TENANT))[0].doc_id
        admin = DocumentAdminService(
            vector_store=vectors, query_cache=cache, collection=COLLECTION
        )
        summary = asyncio.run(admin.takedown_document(TENANT, doc_id))
        assert summary.status == "taken_down"

        assert asyncio.run(retrieval.retrieve(_ctx(), "量子咖啡机", k=10)) == []
        detail = asyncio.run(DocumentAdminService().get_document(TENANT, doc_id))
        assert detail is not None
        assert detail.status == "taken_down"
    finally:
        _cleanup()


def test_takedown_source_takes_down_all_documents():
    _cleanup()
    _seed()
    try:
        vectors = InMemoryVectorStore()
        _index(vectors)
        admin = DocumentAdminService(vector_store=vectors, collection=COLLECTION)
        taken = asyncio.run(admin.takedown_source(TENANT, SOURCE))
        assert len(taken) == 1
        assert all(item.status == "taken_down" for item in taken)
        assert asyncio.run(admin.list_documents(TENANT, status="indexed")) == []
    finally:
        _cleanup()
