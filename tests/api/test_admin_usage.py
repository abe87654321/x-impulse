"""管理面用量分析看板 API（FR-08-10）。"""

from __future__ import annotations

import json

from kb.api.admin_usage import UI_PATH, create_admin_usage_app
from kb.governance.usage_analytics import (
    UsageAggregate,
    UsageAnalyticsService,
    UsageMetrics,
    UsageQuery,
    UsageRow,
)


class _FakeRepo:
    def __init__(self) -> None:
        self.queries: list[UsageQuery] = []

    async def aggregate(self, query: UsageQuery) -> UsageAggregate:
        self.queries.append(query)
        metrics = UsageMetrics(
            questions=2,
            active_users=2,
            answered=1,
            refused=1,
            downvotes=1,
            upvotes=0,
            expert_consultations=1,
            avg_latency_ms=75.0,
        )
        rows = (
            UsageRow(key="eng", metrics=metrics),
            UsageRow(key="unknown", metrics=UsageMetrics(questions=1, refused=1)),
        )
        return UsageAggregate(summary=metrics, rows=rows)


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
    return status, payload


def _headers(**extra: str) -> dict[str, str]:
    base = {"x-principal-id": "admin", "x-roles": "knowledge_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_usage_overview_and_filters():
    repo = _FakeRepo()
    app = create_admin_usage_app(UsageAnalyticsService(repo))

    status, raw = await _call(
        app,
        "GET",
        "/admin/usage",
        headers=_headers(),
        query=b"group_by=department&department=eng&from=2026-01-01T00:00:00Z",
    )
    assert status == 200
    payload = json.loads(raw)
    assert payload["summary"]["resolved_rate"] == 0.5
    assert payload["summary"]["expert_consultations"] == 1
    assert [row["key"] for row in payload["rows"]] == ["eng", "unknown"]
    assert repo.queries[0].group_by == "department"
    assert repo.queries[0].department == "eng"
    assert repo.queries[0].start is not None

    status, _ = await _call(
        app, "GET", "/admin/usage", headers=_headers(), query=b"group_by=bad"
    )
    assert status == 400


async def test_admin_usage_auth_and_ui():
    app = create_admin_usage_app(UsageAnalyticsService(_FakeRepo()))
    status, _ = await _call(app, "GET", "/admin/usage")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/usage", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    status, raw = await _call(app, "GET", UI_PATH)
    assert status == 200
    assert "用量分析看板".encode() in raw
