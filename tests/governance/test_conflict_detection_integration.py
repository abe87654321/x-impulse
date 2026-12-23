"""FR-08-09 冲突检测 Postgres 读取（需要数据库）。"""

from __future__ import annotations

import asyncio

import pytest

from kb.database import Database
from kb.governance.conflict_detection import (
    ConflictDetectionService,
    PostgresConflictRepository,
)

pytestmark = pytest.mark.integration

TENANT = "t_conflict_it"
SOURCE = "src_conflict_it"


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM chunks WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM documents WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM sources WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def _seed() -> None:
    db = Database()
    db.execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'conflict') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    db.execute(
        "INSERT INTO sources (source_id, tenant_id, source_type, display_name) "
        "VALUES ($1, $2, 'upload', 'conflict')",
        SOURCE,
        TENANT,
    )
    for suffix in ("a", "b"):
        doc = f"doc_conflict_{suffix}"
        db.execute(
            """
            INSERT INTO documents
                (doc_id, tenant_id, source_id, external_id, title, content_hash,
                 parser_version)
            VALUES ($1, $2, $3, $4, $5, 'h', 'text-v1')
            """,
            doc,
            TENANT,
            SOURCE,
            suffix,
            f"制度{suffix}",
        )
        db.execute(
            """
            INSERT INTO chunks
                (chunk_id, tenant_id, doc_id, seq, content, content_hash,
                 token_count, char_start, char_end, chunker_version)
            VALUES ($1, $2, $3, 0, $4, 'h', 10, 0, 10, 'c1')
            """,
            f"chk_conflict_{suffix}",
            TENANT,
            doc,
            "员工出差允许乘坐高铁。" if suffix == "a" else "员工出差禁止乘坐高铁。",
        )


def test_conflict_repository_and_service_report():
    _cleanup()
    _seed()
    try:
        service = ConflictDetectionService(PostgresConflictRepository())
        report = asyncio.run(service.report(TENANT, min_similarity=0.6))
        assert report.scanned_chunks == 2
        assert len(report.conflicts) == 1
        assert report.conflicts[0].reason == "polarity"
    finally:
        _cleanup()
