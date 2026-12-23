"""FR-15-08 向量库健康探测。"""

from __future__ import annotations

from kb.governance.vector_health import QdrantVectorHealthProbe, VectorHealthService


class _Transport:
    def __init__(self, responses: dict[str, dict]) -> None:
        self.responses = responses

    def get_json(self, path: str) -> dict:
        if path not in self.responses:
            raise OSError("not found")
        return self.responses[path]


async def test_qdrant_health_probe_parses_collection_and_cluster_info():
    transport = _Transport(
        {
            "collections/kb_chunks": {
                "result": {
                    "status": "green",
                    "points_count": 120,
                    "indexed_vectors_count": 120,
                    "optimizer_status": "ok",
                    "payload_schema": {},
                }
            },
            "collections/kb_chunks/cluster": {
                "result": {
                    "shard_count": 2,
                    "local_shards": [{"shard_id": 0}],
                    "remote_shards": [{"shard_id": 1}],
                    "state": "active",
                }
            },
        }
    )
    probe = QdrantVectorHealthProbe(transport, base_url="http://qdrant:6333")
    service = VectorHealthService(probe)
    health = await service.check("kb_chunks")
    assert health["reachable"] is True
    assert health["provider"] == "qdrant"
    assert health["status"] == "green"
    assert health["points_count"] == 120
    assert health["segments_count"] == 2
    assert health["optimizer_status"] == "ok"
    assert health["replicas"] == 2
    assert health["memory_bytes"] is None

    broken = VectorHealthService(QdrantVectorHealthProbe(_Transport({}), base_url="http://x"))
    down = await broken.check("kb_chunks")
    assert down["reachable"] is False
    assert down["detail"]
