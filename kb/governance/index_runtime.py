"""索引资源隔离运行时门禁 —— FR-16-05。

在时间窗口策略之上消费 `max_index_concurrency`（进程内并发租约）与
`query_reserved_capacity_pct`（查询负载高时拒绝索引，保留查询容量），
索引侧拿不到租约时由调度器延后，不 sleep 重试（I-9）。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env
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


class SharedLeaseBackend(Protocol):
    async def try_acquire(
        self, tenant_id: str, max_slots: int
    ) -> Callable[[], Awaitable[None]] | None: ...


class PostgresSlotLeaseBackend:
    """多副本共享并发租约：用 PostgreSQL advisory lock 占 slot。"""

    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def try_acquire(
        self, tenant_id: str, max_slots: int
    ) -> Callable[[], Awaitable[None]] | None:
        conn = await asyncpg.connect(self._dsn)
        for slot in range(max(1, max_slots)):
            try:
                acquired = await conn.fetchval(
                    "SELECT pg_try_advisory_lock(hashtext($1), $2)",
                    f"kb_index:{tenant_id}",
                    slot,
                )
            except Exception:  # noqa: BLE001 - 连接异常时归还连接并视为不可用
                await conn.close()
                raise
            if acquired:
                async def _release(
                    connection: asyncpg.Connection = conn,
                    key: str = f"kb_index:{tenant_id}",
                    slot_id: int = slot,
                ) -> None:
                    try:
                        await connection.fetchval(
                            "SELECT pg_advisory_unlock(hashtext($1), $2)", key, slot_id
                        )
                    finally:
                        await connection.close()

                return _release
        await conn.close()
        return None


class RuntimeIndexingGate:
    def __init__(
        self,
        policy_service: ResourceIsolationService,
        *,
        query_probe: QueryCapacityProbe,
        slot_backend: SharedLeaseBackend | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._policy_service = policy_service
        self._query_probe = query_probe
        self._slot_backend = slot_backend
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
            if self._slot_backend is not None:
                policy = await self._policy_service.policy_for(tenant_id)
                release_shared = await self._slot_backend.try_acquire(
                    tenant_id, policy.max_index_concurrency
                )
                if release_shared is None:
                    return IndexingLease(
                        IndexAdmissionDecision(False, "max_index_concurrency")
                    )
                return IndexingLease(decision, release_shared)
            self._active[tenant_id] = self._active.get(tenant_id, 0) + 1

        async def _release() -> None:
            async with lock:
                current = self._active.get(tenant_id, 0)
                self._active[tenant_id] = max(0, current - 1)

        return IndexingLease(decision, _release)


__all__ = [
    "PostgresSlotLeaseBackend",
    "QueryCapacityProbe",
    "RuntimeIndexingGate",
    "SharedLeaseBackend",
    "SystemLoadQueryCapacityProbe",
]
