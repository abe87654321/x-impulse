"""系统监控 —— FR-08-12。

汇总服务健康（数据库可达）、队列积压（同步运行/失败、待处理擦除任务、
异常知识源）、GPU/CPU 资源占用与响应耗时（avg / p95，含首字延迟）。
GPU 不可用时显式报告 unavailable，不伪造 0。
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env


@dataclass(frozen=True)
class ResourceSnapshot:
    load_avg_1m: float | None
    load_avg_5m: float | None
    load_avg_15m: float | None
    cpu_count: int | None
    load_per_core: float | None
    gpu: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "cpu": {
                "load_avg_1m": self.load_avg_1m,
                "load_avg_5m": self.load_avg_5m,
                "load_avg_15m": self.load_avg_15m,
                "cpu_count": self.cpu_count,
                "load_per_core": self.load_per_core,
            },
            "gpu": self.gpu,
        }


class ResourceProbe(Protocol):
    def sample(self) -> ResourceSnapshot: ...


class SystemResourceProbe:
    """读取 /proc/loadavg 与可选 nvidia-smi；失败时不编造指标。"""

    def __init__(
        self,
        *,
        proc_root: str | Path = "/proc",
        gpu_command: Sequence[str] | None = None,
        cpu_count: Callable[[], int | None] = os.cpu_count,
    ) -> None:
        self._proc_root = Path(proc_root)
        self._gpu_command = (
            tuple(gpu_command)
            if gpu_command is not None
            else (
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            )
        )
        self._cpu_count = cpu_count

    def sample(self) -> ResourceSnapshot:
        load_avg = self._read_loadavg()
        cpu_count = self._cpu_count()
        load_per_core = (
            None
            if load_avg is None or not cpu_count
            else round(load_avg[0] / cpu_count, 4)
        )
        return ResourceSnapshot(
            load_avg_1m=None if load_avg is None else load_avg[0],
            load_avg_5m=None if load_avg is None else load_avg[1],
            load_avg_15m=None if load_avg is None else load_avg[2],
            cpu_count=cpu_count,
            load_per_core=load_per_core,
            gpu=self._sample_gpu(),
        )

    def _read_loadavg(self) -> tuple[float, float, float] | None:
        try:
            parts = (self._proc_root / "loadavg").read_text(encoding="utf-8").split()
            return float(parts[0]), float(parts[1]), float(parts[2])
        except (OSError, IndexError, ValueError):
            return None

    def _sample_gpu(self) -> dict[str, object]:
        if not self._gpu_command:
            return {"available": False, "reason": "gpu_probe_disabled"}
        try:
            completed = subprocess.run(  # noqa: S603 - 命令为固定可执行与固定参数
                list(self._gpu_command),
                capture_output=True,
                text=True,
                timeout=0.5,
                check=False,
            )
        except FileNotFoundError:
            return {"available": False, "reason": "nvidia_smi_unavailable"}
        except (OSError, subprocess.SubprocessError):
            return {"available": False, "reason": "gpu_probe_failed"}
        if completed.returncode != 0:
            return {"available": False, "reason": "gpu_probe_failed"}
        gpus: list[dict[str, object]] = []
        for index, line in enumerate(completed.stdout.strip().splitlines()):
            parts = [part.strip() for part in line.split(",")]
            if len(parts) != 3:
                continue
            try:
                util, used, total = (float(part) for part in parts)
            except ValueError:
                continue
            gpus.append(
                {
                    "index": index,
                    "utilization_percent": util,
                    "memory_used_mb": used,
                    "memory_total_mb": total,
                }
            )
        if not gpus:
            return {"available": False, "reason": "gpu_probe_empty"}
        return {"available": True, "gpus": gpus}


@dataclass(frozen=True)
class QueueStats:
    running_syncs: int = 0
    failed_syncs: int = 0
    pending_erasure_scopes: int = 0
    error_sources: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "running_syncs": self.running_syncs,
            "failed_syncs_in_window": self.failed_syncs,
            "pending_erasure_scopes": self.pending_erasure_scopes,
            "error_sources": self.error_sources,
        }


@dataclass(frozen=True)
class LatencyStats:
    samples: int = 0
    avg_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    avg_ttft_ms: float | None = None
    p95_ttft_ms: float | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "samples": self.samples,
            "avg_latency_ms": self.avg_latency_ms,
            "p95_latency_ms": self.p95_latency_ms,
            "avg_ttft_ms": self.avg_ttft_ms,
            "p95_ttft_ms": self.p95_ttft_ms,
        }


class SystemMonitorRepository(Protocol):
    async def ping(self) -> bool: ...

    async def queue_stats(self, tenant_id: str, since: datetime) -> QueueStats: ...

    async def latency_stats(self, tenant_id: str, since: datetime) -> LatencyStats: ...


_QUEUE_SQL = """
SELECT
    (SELECT count(*) FROM sync_runs WHERE tenant_id = $1 AND status = 'running') AS running_syncs,
    (SELECT count(*) FROM sync_runs
      WHERE tenant_id = $1 AND status = 'failed' AND started_at >= $2) AS failed_syncs,
    (SELECT count(*) FROM erasure_scopes WHERE tenant_id = $1 AND status = 'PENDING')
        AS pending_erasure_scopes,
    (SELECT count(*) FROM sources WHERE tenant_id = $1 AND status = 'error') AS error_sources
"""

_LATENCY_SQL = """
SELECT
    count(*) AS samples,
    avg(latency_ms)::double precision AS avg_latency_ms,
    percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::double precision
        AS p95_latency_ms,
    avg(ttft_ms)::double precision AS avg_ttft_ms,
    percentile_cont(0.95) WITHIN GROUP (ORDER BY ttft_ms)::double precision
        AS p95_ttft_ms
FROM answers
WHERE tenant_id = $1 AND created_at >= $2
"""


class PostgresSystemMonitorRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def ping(self) -> bool:
        conn = await asyncpg.connect(self._dsn)
        try:
            value = await conn.fetchval("SELECT 1")
        finally:
            await conn.close()
        return bool(value == 1)

    async def queue_stats(self, tenant_id: str, since: datetime) -> QueueStats:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_QUEUE_SQL, tenant_id, since)
        finally:
            await conn.close()
        if row is None:
            return QueueStats()
        return QueueStats(
            running_syncs=int(row["running_syncs"] or 0),
            failed_syncs=int(row["failed_syncs"] or 0),
            pending_erasure_scopes=int(row["pending_erasure_scopes"] or 0),
            error_sources=int(row["error_sources"] or 0),
        )

    async def latency_stats(self, tenant_id: str, since: datetime) -> LatencyStats:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_LATENCY_SQL, tenant_id, since)
        finally:
            await conn.close()
        if row is None:
            return LatencyStats()
        return LatencyStats(
            samples=int(row["samples"] or 0),
            avg_latency_ms=_opt_float(row["avg_latency_ms"]),
            p95_latency_ms=_opt_float(row["p95_latency_ms"]),
            avg_ttft_ms=_opt_float(row["avg_ttft_ms"]),
            p95_ttft_ms=_opt_float(row["p95_ttft_ms"]),
        )


def _opt_float(value: object) -> float | None:
    return None if value is None else float(str(value))


class SystemMonitorService:
    def __init__(
        self,
        repository: SystemMonitorRepository,
        *,
        resource_probe: ResourceProbe | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._probe: ResourceProbe = resource_probe or SystemResourceProbe()
        self._clock = clock or (lambda: datetime.now(UTC))

    async def snapshot(self, tenant_id: str, *, window_minutes: int = 60) -> dict[str, object]:
        if window_minutes <= 0 or window_minutes > 7 * 24 * 60:
            raise ValueError("window_minutes 必须在 1..10080 之间")
        now = self._clock()
        since = now - timedelta(minutes=window_minutes)
        try:
            db_ok = await self._repo.ping()
        except Exception:  # noqa: BLE001 - 健康检查失败应报告 degraded 而非 500
            db_ok = False

        if db_ok:
            queues, latency = await asyncio.gather(
                self._repo.queue_stats(tenant_id, since),
                self._repo.latency_stats(tenant_id, since),
            )
        else:
            queues = QueueStats()
            latency = LatencyStats()
        resources = self._probe.sample()
        return {
            "health": {
                "status": "ok" if db_ok else "degraded",
                "database": "ok" if db_ok else "unavailable",
                "checked_at": now.isoformat(),
            },
            "window_minutes": window_minutes,
            "queues": queues.to_dict(),
            "resources": resources.to_dict(),
            "latency": latency.to_dict(),
        }


__all__ = [
    "LatencyStats",
    "PostgresSystemMonitorRepository",
    "QueueStats",
    "ResourceProbe",
    "ResourceSnapshot",
    "SystemMonitorRepository",
    "SystemMonitorService",
    "SystemResourceProbe",
]
