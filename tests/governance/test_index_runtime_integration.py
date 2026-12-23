"""FR-16-05 多副本共享并发租约（需要数据库）。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.index_runtime import (
    PostgresSlotLeaseBackend,
    RuntimeIndexingGate,
)
from kb.governance.resource_isolation import ResourceIsolationService
from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
from kb.governance.settings_store import InMemorySettingsStore

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 23, 3, 0, tzinfo=UTC)


class _Probe:
    async def utilization_pct(self, tenant_id: str) -> float:
        del tenant_id
        return 5.0


async def _gate() -> RuntimeIndexingGate:
    service = ResourceIsolationService(InMemorySettingsStore(), clock=lambda: NOW)
    await service.update_policy(
        [ROLE_SYSTEM_ADMIN],
        "t_lock",
        {
            "enabled": True,
            "window_start": "00:00",
            "window_end": "23:59",
            "max_index_concurrency": 1,
        },
        updated_by="admin",
    )
    return RuntimeIndexingGate(
        service,
        query_probe=_Probe(),
        slot_backend=PostgresSlotLeaseBackend(),
        clock=lambda: NOW,
    )


async def test_postgres_slot_lease_enforces_concurrency_across_gate_instances():
    first_gate = await _gate()
    second_gate = await _gate()
    lease1 = await first_gate.acquire("t_lock", "src_1")
    assert lease1.decision.allowed is True
    lease2 = await second_gate.acquire("t_lock", "src_1")
    assert lease2.decision.allowed is False
    assert lease2.decision.reason == "max_index_concurrency"
    await lease1.release()
    lease3 = await second_gate.acquire("t_lock", "src_1")
    assert lease3.decision.allowed is True
    await lease3.release()
