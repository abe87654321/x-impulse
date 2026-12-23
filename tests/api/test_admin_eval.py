"""管理面评测运营 API（FR-10）。"""

from __future__ import annotations

import json

from kb.api.admin_eval import create_admin_eval_app
from kb.governance.evaluation_ops import (
    EvaluationAnswer,
    EvaluationService,
    InMemoryEvaluationRepository,
)


class _Runner:
    async def run_case(self, ctx, question):  # noqa: ANN001, ANN201
        del ctx, question
        return EvaluationAnswer("答案", False, ("chk_1",), ("chk_1",))


async def _call(app, method, path, *, headers=None, body=b"", query=b""):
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
        return {"type": "http.request", "body": body, "more_body": False}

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


def _app() -> tuple[object, EvaluationService, InMemoryEvaluationRepository]:
    repo = InMemoryEvaluationRepository()
    service = EvaluationService(repo, runner=_Runner())
    return create_admin_eval_app(service), service, repo


async def test_admin_eval_set_case_run_and_compare():
    app, _, _ = _app()
    body = json.dumps({"name": "回归集", "version": "v1"}).encode()
    status, payload = await _call(app, "POST", "/admin/eval/sets", headers=_headers(), body=body)
    assert status == 201
    set_id = payload["set"]["set_id"]

    status, payload = await _call(
        app,
        "POST",
        f"/admin/eval/sets/{set_id}/cases",
        headers=_headers(),
        body=json.dumps(
            {"question": "报销标准？", "expected_chunk_ids": ["chk_1"], "scenario": "S-01"}
        ).encode(),
    )
    assert status == 201
    assert payload["case"]["expected_chunk_ids"] == ["chk_1"]

    status, payload = await _call(
        app,
        "GET",
        "/admin/eval/sets",
        headers=_headers(),
    )
    assert status == 200
    assert payload["sets"][0]["set_id"] == set_id

    status, payload = await _call(
        app,
        "GET",
        f"/admin/eval/sets/{set_id}",
        headers=_headers(),
    )
    assert status == 200
    assert len(payload["cases"]) == 1

    status, payload = await _call(
        app,
        "POST",
        f"/admin/eval/sets/{set_id}/run",
        headers=_headers(),
        body=json.dumps({"label": "base", "params": {"top_k": 10}}).encode(),
    )
    assert status == 200
    baseline_id = payload["run"]["run_id"]
    assert payload["run"]["metrics"]["hit_rate"] == 1.0

    status, payload = await _call(
        app,
        "POST",
        f"/admin/eval/sets/{set_id}/run",
        headers=_headers(),
        body=json.dumps({"label": "new"}).encode(),
    )
    candidate_id = payload["run"]["run_id"]

    status, payload = await _call(
        app,
        "GET",
        "/admin/eval/compare",
        headers=_headers(),
        query=f"baseline={baseline_id}&candidate={candidate_id}".encode(),
    )
    assert status == 200
    assert payload["regressed"] is False


async def test_admin_eval_from_feedback_and_auth():
    app, service, repo = _app()
    _, created = await _call(
        app,
        "POST",
        "/admin/eval/sets",
        headers=_headers(),
        body=json.dumps({"name": "反馈集", "version": "v1"}).encode(),
    )
    set_id = created["set"]["set_id"]
    repo.add_feedback_context("t1", "fb_1", question_raw="手机 13800138000", answer_text="答案")
    status, payload = await _call(
        app,
        "POST",
        f"/admin/eval/sets/{set_id}/cases/from-feedback",
        headers=_headers(),
        body=json.dumps({"feedback_id": "fb_1", "expected_chunk_ids": ["chk_1"]}).encode(),
    )
    assert status == 201
    assert "[PHONE]" in payload["case"]["question"]

    status, _ = await _call(app, "GET", "/admin/eval/sets")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/eval/sets", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    status, payload = await _call(
        app,
        "POST",
        "/admin/eval/sets",
        headers=_headers(**{"x-actor-type": "agent"}),
        body=b"{}",
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"
    status, _ = await _call(
        app,
        "GET",
        "/admin/eval/sets/set_missing",
        headers=_headers(),
    )
    assert status == 404
