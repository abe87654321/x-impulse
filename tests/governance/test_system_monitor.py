"""FR-08-12 系统监控：健康、队列积压、资源与响应耗时。"""

from __future__ import annotations

from datetime import UTC, datetime

from kb.governance.system_monitor import (
    LatencyStats,
    QueueStats,
    ResourceSnapshot,
    SystemMonitorService,
)


class _FakeRepo:
    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self.since: list[datetime] = []

    async def ping(self) -> bool:
        return self.healthy

    async def queue_stats(self, tenant_id, since):  # noqa: ANN001, ANN201
        del tenant_id
        self.since.append(since)
        return QueueStats(
            running_syncs=2, failed_syncs=1, pending_erasure_scopes=3, error_sources=1
        )

    async def latency_stats(self, tenant_id, since):  # noqa: ANN001, ANN201
        del tenant_id, since
        return LatencyStats(
            samples=5,
            avg_latency_ms=120.0,
            p95_latency_ms=300.0,
            avg_ttft_ms=40.0,
            p95_ttft_ms=90.0,
        )


class _FakeProbe:
    def sample(self) -> ResourceSnapshot:
        return ResourceSnapshot(
            load_avg_1m=1.0,
            load_avg_5m=0.5,
            load_avg_15m=0.25,
            cpu_count=4,
            load_per_core=0.25,
            gpu={"available": False, "reason": "nvidia_smi_unavailable"},
        )


async def test_monitor_snapshot_reports_health_queues_latency_resources():
    repo = _FakeRepo()
    service = SystemMonitorService(
        repo,
        resource_probe=_FakeProbe(),
        clock=lambda: datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
    )

    snapshot = await service.snapshot("t1", window_minutes=30)

    assert snapshot["health"] == {
        "status": "ok",
        "database": "ok",
        "checked_at": "2026-12-23T12:00:00+00:00",
    }
    assert snapshot["queues"]["running_syncs"] == 2
    assert snapshot["latency"]["p95_latency_ms"] == 300.0
    assert snapshot["resources"]["cpu"]["load_per_core"] == 0.25
    assert snapshot["resources"]["gpu"]["available"] is False
    assert repo.since[0] == datetime(2026, 12, 23, 11, 30, tzinfo=UTC)


async def test_monitor_degraded_when_database_unreachable():
    service = SystemMonitorService(
        _FakeRepo(healthy=False), resource_probe=_FakeProbe()
    )

    snapshot = await service.snapshot("t1")

    assert snapshot["health"]["status"] == "degraded"
    assert snapshot["queues"]["running_syncs"] == 0
    assert snapshot["latency"]["samples"] == 0


async def test_monitor_rejects_invalid_window():
    service = SystemMonitorService(_FakeRepo(), resource_probe=_FakeProbe())
    for bad in (0, -1, 20000):
        try:
            await service.snapshot("t1", window_minutes=bad)
        except ValueError:
            continue
        raise AssertionError(f"window_minutes={bad} 应被拒绝")
