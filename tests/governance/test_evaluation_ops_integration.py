"""FR-10 评测集与评测运行 Postgres 持久化（需要数据库）。"""

from __future__ import annotations

import asyncio

import pytest

from kb.database import Database
from kb.governance.evaluation_ops import (
    EvaluationAnswer,
    EvaluationService,
    PostgresEvaluationRepository,
)

pytestmark = pytest.mark.integration

TENANT = "t_eval_it"


class _Runner:
    async def run_case(self, ctx, question):  # noqa: ANN001, ANN201
        del ctx, question
        return EvaluationAnswer("答案", False, ("chk_eval",), ("chk_eval",))


def _cleanup() -> None:
    db = Database()
    db.execute("DELETE FROM eval_runs WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM eval_cases WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM eval_sets WHERE tenant_id = $1", TENANT)
    db.execute("DELETE FROM tenants WHERE tenant_id = $1", TENANT)


def test_eval_postgres_flow():
    _cleanup()
    Database().execute(
        "INSERT INTO tenants (tenant_id, display_name) VALUES ($1, 'eval') "
        "ON CONFLICT DO NOTHING",
        TENANT,
    )
    try:
        service = EvaluationService(
            PostgresEvaluationRepository(), runner=_Runner()
        )
        eval_set = asyncio.run(service.create_set(TENANT, name="集", version="v1"))
        case = asyncio.run(
            service.add_case(
                TENANT,
                eval_set.set_id,
                question="手机 13800138000 报销？",
                expected_chunk_ids=["chk_eval"],
                scenario="S-01",
            )
        )
        assert case.pii_redacted is True
        assert "13800138000" not in case.question

        run = asyncio.run(
            service.run(TENANT, eval_set.set_id, ctx=object(), label="base")
        )
        assert run.metrics["hit_rate"] == 1.0
        stored = asyncio.run(service.get_run(TENANT, run.run_id))
        assert stored.run_id == run.run_id
        assert stored.set_version == "v1"
        report = asyncio.run(service.compare(TENANT, run.run_id, run.run_id))
        assert report.regressed is False
    finally:
        _cleanup()
