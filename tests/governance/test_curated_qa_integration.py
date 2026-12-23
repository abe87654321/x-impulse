"""FR-08-06 精选问答 Postgres 持久化（需要数据库）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kb.database import Database
from kb.governance.curated_qa import (
    CuratedQaService,
    PostgresCuratedQaRepository,
)

pytestmark = pytest.mark.integration

TENANT = "t_curated_it"


def _cleanup() -> None:
    Database().execute("DELETE FROM curated_qa WHERE tenant_id = $1", TENANT)


def test_curated_qa_postgres_create_review_update_match():
    _cleanup()
    db = Database()
    db.execute("INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'qa') "
               "ON CONFLICT DO NOTHING", TENANT)
    try:
        now = datetime(2026, 12, 23, tzinfo=UTC)
        service = CuratedQaService(
            PostgresCuratedQaRepository(), clock=lambda: now
        )
        created = asyncio.run(
            service.create(
                TENANT,
                question_pattern="年假怎么请？",
                answer_text="OA 申请",
                owner_id="hr",
                citations=[{"doc_id": "doc_1"}],
                effective_until=now + timedelta(days=1),
            )
        )
        assert created.review_state == "needs_review"
        assert asyncio.run(service.match(TENANT, "年假怎么请？")) is None

        asyncio.run(service.review(TENANT, created.qa_id, "active"))
        matched = asyncio.run(service.match(TENANT, "  年假怎么请？  "))
        assert matched is not None
        assert matched.citations == ({"doc_id": "doc_1"},)

        active = asyncio.run(service.list(TENANT, active_only=True))
        assert [item.qa_id for item in active] == [created.qa_id]

        updated = asyncio.run(
            service.update(TENANT, created.qa_id, {"answer_text": "新版 OA 申请"})
        )
        assert updated.review_state == "needs_review"
        assert asyncio.run(service.match(TENANT, "年假怎么请？")) is None
    finally:
        _cleanup()
