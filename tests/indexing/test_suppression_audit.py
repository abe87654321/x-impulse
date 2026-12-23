"""FR-15-04 抑制清单命中写 security 审计。"""

from __future__ import annotations

from kb.audit.writer import AuditEvent
from kb.indexing.pipeline import IndexingPipeline
from kb.indexing.suppression import InMemorySuppressionChecker, document_scope_key
from kb.parsing.chunking import ChunkingConfig, chunk_document
from kb.parsing.normalize import normalize
from tests.indexing.fakes import FakeConnector, FakeDoc, InMemoryStore

TENANT = "default"
SOURCE = "src_sup"


class _Audit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def append(self, event: AuditEvent, *, now=None):  # noqa: ANN001, ANN201
        del now
        self.events.append(event)
        return str(len(self.events))


async def test_suppression_hits_emit_security_audit_events():
    audit = _Audit()
    text = "唯一的一段内容。"
    hashes = {c.content_hash for c in chunk_document(normalize(text))}
    checker = InMemorySuppressionChecker(
        {
            (TENANT, "document", document_scope_key(SOURCE, "ext-doc")),
            *{(TENANT, "chunk_hash", h) for h in hashes},
        }
    )
    pipeline = IndexingPipeline(
        FakeConnector([FakeDoc("ext-doc", "文档"), FakeDoc("ext-chunk", text)]),
        InMemoryStore(),
        tenant_id=TENANT,
        source_id=SOURCE,
        chunking=ChunkingConfig(target_tokens=20, max_tokens=30, min_tokens=5, overlap_ratio=0.0),
        suppression=checker,
        audit=audit,
    )
    stats = await pipeline.run()
    assert stats.suppressed == 2
    assert [e.action for e in audit.events] == ["suppression_hit", "suppression_hit"]
    assert all(e.category == "security" for e in audit.events)
    assert {e.target_type for e in audit.events} == {"document", "chunk_hash"}
