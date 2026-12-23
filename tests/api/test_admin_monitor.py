"""管理面系统监控 API（FR-08-12）。"""

from __future__ import annotations

import json

from kb.api.admin_monitor import create_admin_monitor_app
from kb.governance.system_monitor import (
    LatencyStats,
    QueueStats,
    ResourceSnapshot,
    SystemMonitorService,
)


class _Repo:
    async def ping(self) -> bool:
        return True

    async def queue_stats(self, tenant_id, since):  # noqa: ANN001, ANN201
        del tenant_id, since
        return QueueStats(running_syncs=1)

    async def latency_stats(self, tenant_id, since):  # noqa: ANN001, ANN201
        del tenant_id, since
        return LatencyStats(samples=3, avg_latency_ms=10.0)


class _Probe:
    def sample(self) -> ResourceSnapshot:
        return ResourceSnapshot(0.1, 0.2, 0.3, 2, 0.05, {"available": False})


async def _call(app, method, path, *, headers=None, query=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query,
        "headers": [
            (key.encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload)


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "system_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_monitor_endpoint():
    app = create_admin_monitor_app(
        SystemMonitorService(_Repo(), resource_probe=_Probe())
    )
    status, payload = await _call(
        app, "GET", "/admin/monitor", headers=_headers(), query=b"window_minutes=15"
    )
    assert status == 200
    assert payload["health"]["status"] == "ok"
    assert payload["queues"]["running_syncs"] == 1
    assert payload["window_minutes"] == 15

    status, _ = await _call(
        app, "GET", "/admin/monitor", headers=_headers(), query=b"window_minutes=x"
    )
    assert status == 400
    status, _ = await _call(app, "GET", "/admin/monitor")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/monitor", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
