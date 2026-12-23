"""FR-14-05 知识来源授权依据：未授权源阻止进入索引。"""

from __future__ import annotations

import pytest

from kb.indexing.pipeline import IndexingPipeline
from kb.ingestion.contract import DocumentRef
from kb.ingestion.source_authorization import SourceUnauthorizedError
from tests.indexing.fakes import FakeConnector, FakeDoc, InMemoryStore

TENANT = "default"
SOURCE = "src_auth"


class _Checker:
    def __init__(self, authorized: bool) -> None:
        self.authorized = authorized
        self.calls: list[tuple[str, str]] = []

    async def is_authorized(self, tenant_id: str, source_id: str) -> bool:
        self.calls.append((tenant_id, source_id))
        return self.authorized


def _pipeline(connector, store, checker=None) -> IndexingPipeline:  # noqa: ANN001
    return IndexingPipeline(
        connector,
        store,
        tenant_id=TENANT,
        source_id=SOURCE,
        authorization=checker,
    )


async def test_unauthorized_source_is_blocked_from_indexing():
    store = InMemoryStore()
    checker = _Checker(False)
    pipeline = _pipeline(FakeConnector([FakeDoc("ext-1", "内容。")]), store, checker)

    with pytest.raises(SourceUnauthorizedError):
        await pipeline.run()
    assert store.prepared == {}
    assert checker.calls == [(TENANT, SOURCE)]


async def test_unauthorized_source_is_blocked_on_single_document_index():
    store = InMemoryStore()
    connector = FakeConnector([FakeDoc("ext-1", "内容。")])
    pipeline = _pipeline(connector, store, _Checker(False))
    ref = DocumentRef(
        external_id="ext-1", path=None, version="1", updated_at=None,
        size_bytes=None, container_id=None,
    )
    with pytest.raises(SourceUnauthorizedError):
        await pipeline.index_ref(ref)
    assert store.prepared == {}


async def test_authorized_source_is_indexed_normally():
    store = InMemoryStore()
    checker = _Checker(True)
    pipeline = _pipeline(FakeConnector([FakeDoc("ext-1", "内容。")]), store, checker)

    stats = await pipeline.run()
    assert stats.indexed == 1
    assert checker.calls
