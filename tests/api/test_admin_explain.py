"""FR-14-09 模型行为可解释：答案全链路回放 API。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from kb.api.admin_explain import create_admin_explain_app
from kb.governance.answer_explain import AnswerExplainService, AnswerExplanation


class _Repo:
    def __init__(self, found: bool = True) -> None:
        self.found = found
        self.calls: list[tuple[str, str]] = []

    async def load(self, tenant_id: str, answer_id: str):  # noqa: ANN201
        self.calls.append((tenant_id, answer_id))
        if not self.found:
            return None
        return AnswerExplanation(
            answer_id=answer_id,
            tenant_id=tenant_id,
            query_id="qry_1",
            answer={"text": "答案。", "refused": False, "refusal_reason": None,
                    "model_name": "m", "model_version": "v1", "latency_ms": 100,
                    "ttft_ms": 20, "created_at": datetime(2026, 12, 23, tzinfo=UTC).isoformat()},
            query={"query_id": "qry_1", "channel": "web", "raw_text": None,
                   "text_hash": "h", "intent_class": "policy"},
            citations=({"citation_id": "cit_1", "doc_id": "doc_1", "chunk_id": "chk_1"},),
            audit_events=({"action": "answered", "category": "answer"},),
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
    base = {"x-principal-id": "admin", "x-roles": "security_auditor", "x-tenant-id": "t1"}
    base.update(extra)
    return base


async def test_admin_explain_returns_full_replay_chain():
    repo = _Repo()
    app = create_admin_explain_app(AnswerExplainService(repo))
    status, payload = await _call(
        app, "GET", "/admin/answers/ans_1/explain", headers=_headers()
    )
    assert status == 200
    assert payload["explanation"]["answer_id"] == "ans_1"
    assert payload["explanation"]["query"]["query_id"] == "qry_1"
    assert payload["explanation"]["citations"][0]["doc_id"] == "doc_1"
    assert payload["explanation"]["audit_events"][0]["action"] == "answered"
    assert repo.calls == [("t1", "ans_1")]

    repo.found = False
    status, _ = await _call(
        app, "GET", "/admin/answers/missing/explain", headers=_headers()
    )
    assert status == 404


async def test_admin_explain_auth():
    app = create_admin_explain_app(AnswerExplainService(_Repo(found=False)))
    status, _ = await _call(app, "GET", "/admin/answers/ans_1/explain")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/answers/ans_1/explain", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    status, _ = await _call(
        app, "POST", "/admin/answers/ans_1/explain", headers=_headers()
    )
    assert status == 404
