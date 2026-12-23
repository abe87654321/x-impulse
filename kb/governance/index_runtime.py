"""索引资源隔离运行时门禁 —— FR-16-05。

在时间窗口策略之上消费 `max_index_concurrency`（进程内并发租约）与
`query_reserved_capacity_pct`（查询负载高时拒绝索引，保留查询容量），
索引侧拿不到租约时由调度器延后，不 sleep 重试（I-9）。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from kb.governance.resource_isolation import (
    IndexAdmissionDecision,
    IndexingLease,
    ResourceIsolationService,
)
from kb.governance.system_monitor import ResourceProbe, SystemResourceProbe


class QueryCapacityProbe(Protocol):
    async def utilization_pct(self, tenant_id: str) -> float: ...


class SystemLoadQueryCapacityProbe:
    """以 load_per_core*100 近似查询侧资源占用比例。"""

    def __init__(self, probe: ResourceProbe | None = None) -> None:
        self._probe: ResourceProbe = probe or SystemResourceProbe()

    async def utilization_pct(self, tenant_id: str) -> float:
        del tenant_id
        sample = self._probe.sample()
        if sample.load_per_core is None:
            return 0.0
        return round(min(100.0, max(0.0, sample.load_per_core * 100)), 2)


class RuntimeIndexingGate:
    def __init__(
        self,
        policy_service: ResourceIsolationService,
        *,
        query_probe: QueryCapacityProbe,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._policy_service = policy_service
        self._query_probe = query_probe
        self._clock = clock or (lambda: datetime.now(UTC))
        self._active: dict[str, int] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def admit(
        self, tenant_id: str, source_id: str, *, now: datetime | None = None
    ) -> IndexAdmissionDecision:
        moment = now or self._clock()
        window_decision = await self._policy_service.admit(
            tenant_id, source_id, now=moment
        )
        if not window_decision.allowed:
            return window_decision
        if window_decision.reason == "isolation_disabled":
            return window_decision
        policy = await self._policy_service.policy_for(tenant_id)
        utilization = await self._query_probe.utilization_pct(tenant_id)
        allowed_query_cap = 100.0 - policy.query_reserved_capacity_pct
        if utilization > allowed_query_cap:
            return IndexAdmissionDecision(False, "query_reserved_capacity")
        if self._active.get(tenant_id, 0) >= policy.max_index_concurrency:
            return IndexAdmissionDecision(False, "max_index_concurrency")
        return IndexAdmissionDecision(True, "within_index_window_and_capacity")

    async def acquire(
        self, tenant_id: str, source_id: str, *, now: datetime | None = None
    ) -> IndexingLease:
        lock = self._locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            decision = await self.admit(tenant_id, source_id, now=now)
            if not decision.allowed or decision.reason == "isolation_disabled":
                return IndexingLease(decision)
            self._active[tenant_id] = self._active.get(tenant_id, 0) + 1

        async def _release() -> None:
            async with lock:
                current = self._active.get(tenant_id, 0)
                self._active[tenant_id] = max(0, current - 1)

        return IndexingLease(decision, _release)


__all__ = [
    "QueryCapacityProbe",
    "RuntimeIndexingGate",
    "SystemLoadQueryCapacityProbe",
]
