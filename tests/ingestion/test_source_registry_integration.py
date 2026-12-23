"""FR-08-01 知识源管理：增删改查、校验与租户隔离。"""

from __future__ import annotations

import asyncio

import pytest

from kb.database import Database
from kb.ingestion.source_registry import (
    PostgresSourceRegistry,
    SourceAdminError,
    SourceAlreadyExistsError,
    SourceInUseError,
    SourceNotFoundError,
)

pytestmark = pytest.mark.integration

TENANT = "t_sources_it"
OTHER = "t_sources_other_it"


def _cleanup() -> None:
    db = Database()
    for tenant in (TENANT, OTHER):
        db.execute("DELETE FROM documents WHERE tenant_id = $1", tenant)
        db.execute("DELETE FROM sources WHERE tenant_id = $1", tenant)
        db.execute("DELETE FROM tenants WHERE tenant_id = $1", tenant)


def _seed() -> None:
    db = Database()
    for tenant in (TENANT, OTHER):
        db.execute(
            "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, $2)",
            tenant,
            tenant,
        )


def test_source_registry_crud_and_validation():
    _cleanup()
    _seed()
    try:
        registry = PostgresSourceRegistry()
        created = asyncio.run(
            registry.create(
                TENANT,
                source_id="src_a",
                source_type="confluence",
                display_name="Confluence",
                config={"base_url": "https://wiki.example"},
                sync_policy="scheduled",
                sync_interval_sec=3600,
                scope_rules={"include": ["ENG"]},
            )
        )
        assert created.source_id == "src_a"
        assert created.audience == "internal_only"
        assert created.status == "active"

        assert [s.source_id for s in asyncio.run(registry.list(TENANT))] == ["src_a"]
        assert asyncio.run(registry.list(OTHER)) == []
        assert asyncio.run(registry.get(TENANT, "src_a")) is not None
        assert asyncio.run(registry.get(OTHER, "src_a")) is None

        updated = asyncio.run(
            registry.update(
                TENANT,
                "src_a",
                display_name="Confluence 新版",
                sync_policy="manual",
                audience="customer_safe",
                status="paused",
            )
        )
        assert updated.display_name == "Confluence 新版"
        assert updated.sync_policy == "manual"
        assert updated.audience == "customer_safe"
        assert updated.status == "paused"

        with pytest.raises(SourceAlreadyExistsError):
            asyncio.run(
                registry.create(
                    TENANT,
                    source_id="src_a",
                    source_type="confluence",
                    display_name="dup",
                )
            )
        with pytest.raises(SourceAdminError):
            asyncio.run(
                registry.create(
                    TENANT,
                    source_id="src_bad",
                    source_type="unknown",
                    display_name="bad",
                )
            )
        with pytest.raises(SourceAdminError):
            asyncio.run(
                registry.create(
                    TENANT,
                    source_id="src_bad2",
                    source_type="upload",
                    display_name="bad",
                    sync_policy="hourly",
                )
            )
        with pytest.raises(SourceAdminError):
            asyncio.run(
                registry.create(
                    TENANT,
                    source_id="src_bad3",
                    source_type="upload",
                    display_name="bad",
                    sync_interval_sec=0,
                )
            )
        with pytest.raises(SourceNotFoundError):
            asyncio.run(registry.update(TENANT, "missing", display_name="x"))

        asyncio.run(registry.delete(TENANT, "src_a"))
        assert asyncio.run(registry.get(TENANT, "src_a")) is None
        with pytest.raises(SourceNotFoundError):
            asyncio.run(registry.delete(TENANT, "src_a"))
    finally:
        _cleanup()


def test_deleting_source_with_documents_is_rejected():
    _cleanup()
    _seed()
    try:
        registry = PostgresSourceRegistry()
        asyncio.run(
            registry.create(
                TENANT,
                source_id="src_docs",
                source_type="upload",
                display_name="docs",
                sync_policy="manual",
            )
        )
        Database().execute(
            """
            INSERT INTO documents
                (doc_id, tenant_id, source_id, external_id, title, content_hash,
                 parser_version, status)
            VALUES ('doc_src', $1, 'src_docs', 'ext-1', 't', 'h', 'text-v1', 'indexed')
            """,
            TENANT,
        )
        with pytest.raises(SourceInUseError):
            asyncio.run(registry.delete(TENANT, "src_docs"))
    finally:
        _cleanup()
