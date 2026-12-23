"""FR-16-05 索引侧资源隔离：查询高峰只允许在批处理窗口建索引。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.resource_isolation import (
    IndexAdmissionDecision,
    IndexingDeferredError,
    IndexingLease,
    ResourceIsolationError,
    ResourceIsolationService,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore
from kb.indexing.pipeline import IndexingPipeline
from tests.indexing.fakes import FakeConnector, FakeDoc, InMemoryStore


def _service(now: datetime) -> ResourceIsolationService:
    return ResourceIsolationService(
        InMemorySettingsStore(), clock=lambda: now
    )


async def test_policy_defaults_validation_and_window_decision():
    service = _service(datetime(2026, 12, 23, 3, 0, tzinfo=UTC))
    assert (await service.policy_for("t1")).enabled is False
    decision = await service.admit("t1", "src_1")
    assert decision.allowed is True and decision.reason == "isolation_disabled"

    with pytest.raises(SettingsWriteDenied):
        await service.update_policy(
            [ROLE_EMPLOYEE], "t1", {"enabled": True}, updated_by="e"
        )
    policy = await service.update_policy(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"enabled": True, "window_start": "02:00", "window_end": "04:00",
         "query_reserved_capacity_pct": 30},
        updated_by="admin",
    )
    assert policy.enabled is True
    assert (await service.admit("t1", "src_1")).allowed is True

    off_hours = _service(datetime(2026, 12, 23, 10, 0, tzinfo=UTC))
    # 独立 store 需要配置；复用同一 store
    await off_hours.update_policy(
        [ROLE_SYSTEM_ADMIN], "t1",
        {"enabled": True, "window_start": "02:00", "window_end": "04:00"},
        updated_by="admin",
    )
    denied = await off_hours.admit("t1", "src_1")
    assert denied.allowed is False
    assert denied.next_window_start is not None
    assert denied.next_window_start.hour == 2

    with pytest.raises(ResourceIsolationError):
        await off_hours.update_policy(
            [ROLE_SYSTEM_ADMIN], "t1", {"window_start": "25:00"}, updated_by="admin"
        )
    with pytest.raises(ResourceIsolationError):
        await off_hours.update_policy(
            [ROLE_SYSTEM_ADMIN], "t1", {"query_reserved_capacity_pct": 100},
            updated_by="admin",
        )


async def test_wrapping_window_and_pipeline_gate():
    service = _service(datetime(2026, 12, 23, 23, 30, tzinfo=UTC))
    await service.update_policy(
        [ROLE_SYSTEM_ADMIN], "t1",
        {"enabled": True, "window_start": "23:00", "window_end": "01:00"},
        updated_by="admin",
    )
    assert (await service.admit("t1", "src_1")).allowed is True

    class _DenyGate:
        async def acquire(self, tenant_id, source_id, *, now=None):  # noqa: ANN001, ANN201
            del tenant_id, source_id, now
            return IndexingLease(
                IndexAdmissionDecision(False, "outside_index_window")
            )

    store = InMemoryStore()
    pipeline = IndexingPipeline(
        FakeConnector([FakeDoc("ext-1", "内容。")]),
        store,
        tenant_id="t1",
        source_id="src_1",
        index_gate=_DenyGate(),
    )
    with pytest.raises(IndexingDeferredError):
        await pipeline.run()
    assert store.prepared == {}
    assert IndexingDeferredError and IndexingDeferredError.__name__
