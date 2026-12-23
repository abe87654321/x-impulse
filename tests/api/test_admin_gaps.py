"""管理面知识盲区报告 API（FR-08-08）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from kb.api.admin_gaps import create_admin_gaps_app
from kb.governance.knowledge_gaps import KnowledgeGap, KnowledgeGapService


class _Repo:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def report(self, tenant_id, *, start=None, end=None, min_count=2, limit=20):  # noqa: ANN001, ANN201
        self.calls.append(
            {
                "tenant_id": tenant_id,
                "start": start,
                "end": end,
                "min_count": min_count,
                "limit": limit,
            }
        )
        return (
            KnowledgeGap(
                text_hash="h1",
                sample_question=None,
                question_count=5,
                distinct_users=3,
                top_refusal_reason="no_evidence",
                refusal_reasons=("no_evidence",),
                channels=("web",),
                last_asked_at=datetime(2026, 12, 23, tzinfo=UTC),
            ),
        )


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
    base = {"x-principal-id": "admin", "x-roles": "knowledge_admin", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_gaps_report_and_auth():
    repo = _Repo()
    app = create_admin_gaps_app(KnowledgeGapService(repo))
    status, payload = await _call(
        app,
        "GET",
        "/admin/knowledge-gaps",
        headers=_headers(),
        query=b"min_count=3&limit=5&from=2026-12-01T00:00:00Z",
    )
    assert status == 200
    assert payload["gaps"][0]["text_hash"] == "h1"
    assert payload["gaps"][0]["sample_question"] is None
    assert payload["filters"]["min_count"] == 3
    assert repo.calls[0]["limit"] == 5
    assert repo.calls[0]["start"] is not None

    status, _ = await _call(
        app, "GET", "/admin/knowledge-gaps", headers=_headers(), query=b"min_count=0"
    )
    assert status == 400
    status, _ = await _call(app, "GET", "/admin/knowledge-gaps")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/knowledge-gaps", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
