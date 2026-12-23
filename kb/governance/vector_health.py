"""向量库健康检查 —— FR-15-08。

探测 Qdrant collection 状态（points/indexed/status/optimizer）与 cluster 信息
（shard 数作为 replicas/segment 观测）；Qdrant 未暴露的字段显式返回 null，
不编造内存占用。内存向量库返回 provider=memory。
"""

from __future__ import annotations

import asyncio
import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


class VectorHealthError(ValueError):
    """向量库健康检查参数非法。"""


@dataclass(frozen=True)
class VectorHealth:
    provider: str
    collection: str
    reachable: bool
    status: str
    points_count: int | None = None
    indexed_vectors_count: int | None = None
    segments_count: int | None = None
    optimizer_status: str | None = None
    memory_bytes: int | None = None
    replicas: int | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "collection": self.collection,
            "reachable": self.reachable,
            "status": self.status,
            "points_count": self.points_count,
            "indexed_vectors_count": self.indexed_vectors_count,
            "segments_count": self.segments_count,
            "optimizer_status": self.optimizer_status,
            "memory_bytes": self.memory_bytes,
            "replicas": self.replicas,
            "detail": self.detail,
        }


class VectorHealthProbe(Protocol):
    async def check(self, collection: str) -> VectorHealth: ...


class QdrantHealthTransport(Protocol):
    def get_json(self, path: str) -> dict[str, object]: ...


class UrllibQdrantHealthTransport:
    def __init__(self, base_url: str, *, timeout: float = 1.0) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def get_json(self, path: str) -> dict[str, object]:
        url = f"{self._base}/{path.lstrip('/')}"
        with urllib.request.urlopen(url, timeout=self._timeout) as response:  # noqa: S310
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Qdrant 返回不是 JSON 对象")
        return payload


class QdrantVectorHealthProbe:
    def __init__(
        self,
        transport: QdrantHealthTransport,
        *,
        base_url: str = "http://localhost:6333",
        provider: str = "qdrant",
    ) -> None:
        del base_url
        self._transport = transport
        self._provider = provider

    async def check(self, collection: str) -> VectorHealth:
        try:
            data = await asyncio.to_thread(
                self._transport.get_json, f"collections/{collection}"
            )
            result = data.get("result")
            result = result if isinstance(result, dict) else {}
            cluster: dict[str, object] = {}
            try:
                cluster_data = await asyncio.to_thread(
                    self._transport.get_json, f"collections/{collection}/cluster"
                )
                raw_cluster = cluster_data.get("result")
                if isinstance(raw_cluster, dict):
                    cluster = raw_cluster
            except Exception:  # noqa: BLE001 - cluster 信息可选
                cluster = {}
        except Exception as exc:  # noqa: BLE001 - 不可达转为健康报告
            return VectorHealth(
                provider=self._provider,
                collection=collection,
                reachable=False,
                status="unreachable",
                detail=f"{type(exc).__name__}: {exc}",
            )
        optimizer_raw = result.get("optimizer_status")
        if isinstance(optimizer_raw, dict):
            optimizer: str | None = str(optimizer_raw.get("status", optimizer_raw))
        else:
            optimizer = None if optimizer_raw is None else str(optimizer_raw)
        shard_count = cluster.get("shard_count")
        segments = (
            int(shard_count)
            if isinstance(shard_count, int)
            else result.get("segments_count")
        )
        replicas = int(shard_count) if isinstance(shard_count, int) else None
        memory = result.get("memory_bytes")
        return VectorHealth(
            provider=self._provider,
            collection=collection,
            reachable=True,
            status=str(result.get("status", "unknown")),
            points_count=_opt_int(result.get("points_count")),
            indexed_vectors_count=_opt_int(result.get("indexed_vectors_count")),
            segments_count=_opt_int(segments),
            optimizer_status=optimizer,
            memory_bytes=_opt_int(memory),
            replicas=replicas,
            detail=None,
        )


class MemoryVectorHealthProbe:
    async def check(self, collection: str) -> VectorHealth:
        return VectorHealth(
            provider="memory",
            collection=collection,
            reachable=True,
            status="memory",
            detail="进程内向量库，无外部 segment/compaction 指标",
        )


def _opt_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value))
    except ValueError:
        return None


class VectorHealthService:
    def __init__(
        self,
        probe: VectorHealthProbe,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._probe = probe
        self._clock = clock or (lambda: datetime.now(UTC))

    async def check(self, collection: str) -> dict[str, object]:
        if not isinstance(collection, str) or not collection.strip():
            raise VectorHealthError("collection 不能为空")
        health = await self._probe.check(collection.strip())
        payload = health.to_dict()
        payload["checked_at"] = self._clock().isoformat()
        return payload


__all__ = [
    "MemoryVectorHealthProbe",
    "QdrantHealthTransport",
    "QdrantVectorHealthProbe",
    "UrllibQdrantHealthTransport",
    "VectorHealth",
    "VectorHealthError",
    "VectorHealthProbe",
    "VectorHealthService",
]
