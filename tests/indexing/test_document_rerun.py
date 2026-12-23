"""FR-08-02 单篇重跑：强制重切分与源文档缺失处理。"""

from __future__ import annotations

import pytest

from kb.indexing.document_rerun import DocumentRerunner, SourceDocumentNotFoundError
from kb.indexing.ids import document_id
from kb.indexing.pipeline import IndexingPipeline
from kb.parsing.chunking import ChunkingConfig
from tests.indexing.fakes import FakeConnector, FakeDoc, InMemoryStore

TENANT = "default"
SOURCE = "src_rerun"
DOC = document_id(SOURCE, "ext-1")


def _rerunner(connector: FakeConnector, store: InMemoryStore) -> DocumentRerunner:
    def pipeline_for(tenant_id: str, source_id: str, conn: FakeConnector) -> IndexingPipeline:
        return IndexingPipeline(
            conn,
            store,
            tenant_id=tenant_id,
            source_id=source_id,
            chunking=ChunkingConfig(
                target_tokens=20, max_tokens=30, min_tokens=5, overlap_ratio=0.0
            ),
        )

    return DocumentRerunner(
        connector_for=lambda _tenant, _source: connector,
        pipeline_for=pipeline_for,
    )


async def test_rerun_forces_reindex_even_when_content_unchanged():
    store = InMemoryStore()
    connector = FakeConnector([FakeDoc("ext-1", "内容不变。")])
    pipeline = IndexingPipeline(connector, store, tenant_id=TENANT, source_id=SOURCE)
    await pipeline.run()
    assert store.prepared[DOC].doc_version == "1"

    outcome = await _rerunner(connector, store).rerun_document(TENANT, SOURCE, "ext-1")

    assert outcome.status == "indexed"
    assert store.prepared[DOC].doc_version == "2"


async def test_rerun_picks_up_changed_content():
    store = InMemoryStore()
    connector = FakeConnector([FakeDoc("ext-1", "旧内容。")])
    pipeline = IndexingPipeline(connector, store, tenant_id=TENANT, source_id=SOURCE)
    await pipeline.run()

    connector.docs["ext-1"].text = "新内容，已经变化。"
    outcome = await _rerunner(connector, store).rerun_document(TENANT, SOURCE, "ext-1")

    assert outcome.status == "indexed"
    prepared = store.prepared[DOC]
    assert prepared.chunks[0].content == "新内容，已经变化。"


async def test_rerun_missing_source_document_raises():
    store = InMemoryStore()
    connector = FakeConnector([FakeDoc("ext-1", "内容。")])

    with pytest.raises(SourceDocumentNotFoundError):
        await _rerunner(connector, store).rerun_document(TENANT, SOURCE, "ext-missing")
