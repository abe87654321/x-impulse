"""FR-16-05 索引资源隔离运行时：并发上限与查询预留容量。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.index_runtime import (
    RuntimeIndexingGate,
    SystemLoadQueryCapacityProbe,
)
from kb.governance.resource_isolation import (
    ResourceIsolationService,
)
from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
from kb.governance.settings_store import InMemorySettingsStore
from kb.governance.system_monitor import ResourceSnapshot
from kb.indexing.pipeline import IndexingPipeline
from tests.indexing.fakes import FakeConnector, FakeDoc, InMemoryStore

NOW = datetime(2026, 12, 23, 3, 0, tzinfo=UTC)


class _Probe:
    def __init__(self, util: float) -> None:
        self.util = util

    async def utilization_pct(self, tenant_id: str) -> float:
        del tenant_id
        return self.util


class _ResourceProbe:
    def __init__(self, load_per_core: float | None) -> None:
        self.load_per_core = load_per_core

    def sample(self) -> ResourceSnapshot:
        return ResourceSnapshot(
            load_avg_1m=self.load_per_core,
            load_avg_5m=None,
            load_avg_15m=None,
            cpu_count=4 if self.load_per_core is not None else None,
            load_per_core=self.load_per_core,
            gpu={"available": False},
        )


async def _service() -> ResourceIsolationService:
    service = ResourceIsolationService(InMemorySettingsStore(), clock=lambda: NOW)
    await service.update_policy(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {
            "enabled": True,
            "window_start": "00:00",
            "window_end": "23:59",
            "max_index_concurrency": 1,
            "query_reserved_capacity_pct": 20,
        },
        updated_by="admin",
    )
    return service


async def test_runtime_gate_enforces_concurrency_and_query_capacity():
    service = await _service()
    gate = RuntimeIndexingGate(service, query_probe=_Probe(10.0), clock=lambda: NOW)
    lease = await gate.acquire("t1", "src_1")
    assert lease.decision.allowed is True
    second = await gate.acquire("t1", "src_1")
    assert second.decision.allowed is False
    assert second.decision.reason == "max_index_concurrency"
    await lease.release()
    third = await gate.acquire("t1", "src_1")
    assert third.decision.allowed is True
    await third.release()

    busy = RuntimeIndexingGate(service, query_probe=_Probe(85.0), clock=lambda: NOW)
    denied = await busy.acquire("t1", "src_1")
    assert denied.decision.allowed is False
    assert denied.decision.reason == "query_reserved_capacity"
    await denied.release()


async def test_pipeline_releases_runtime_lease_and_probe_uses_load():
    service = await _service()
    gate = RuntimeIndexingGate(service, query_probe=_Probe(10.0), clock=lambda: NOW)
    store = InMemoryStore()
    pipeline = IndexingPipeline(
        FakeConnector([FakeDoc("ext-1", "内容。")]), store, tenant_id="t1",
        source_id="src_1", index_gate=gate,
    )
    stats = await pipeline.run()
    assert stats.indexed == 1
    assert gate._active.get("t1", 0) == 0
    await pipeline.run()
    assert gate._active.get("t1", 0) == 0

    probe = SystemLoadQueryCapacityProbe(_ResourceProbe(0.5))
    assert await probe.utilization_pct("t1") == 50.0
    assert await SystemLoadQueryCapacityProbe(_ResourceProbe(None)).utilization_pct("t1") == 0.0


async def test_wrap_and_disabled_gate():
    service = await _service()
    assert (await service.acquire("t1", "src_1")).decision.allowed is True
    await service.update_policy(
        [ROLE_SYSTEM_ADMIN], "t1", {"enabled": False}, updated_by="admin"
    )
    gate = RuntimeIndexingGate(service, query_probe=_Probe(99.0), clock=lambda: NOW)
    lease = await gate.acquire("t1", "src_1")
    assert lease.decision.allowed is True
    await lease.release()
    assert pytest
