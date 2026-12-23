"""FR-08-09 冲突检测：规则检测矛盾文档 + 管理面报告 API。"""

from __future__ import annotations

import json

import pytest

from kb.api.admin_conflicts import create_admin_conflicts_app
from kb.governance.conflict_detection import (
    ConflictChunk,
    ConflictDetectionService,
    detect_conflicts,
)


def _chunk(chunk_id: str, doc_id: str, content: str, title: str = "制度") -> ConflictChunk:
    return ConflictChunk(
        chunk_id=chunk_id, doc_id=doc_id, title=title, content=content
    )


def test_detect_polarity_conflict_between_similar_chunks():
    chunks = (
        _chunk("chk_1", "doc_1", "员工出差可以乘坐高铁二等座。"),
        _chunk("chk_2", "doc_2", "员工出差禁止乘坐高铁二等座。"),
        _chunk("chk_3", "doc_3", "食堂午餐时间为十二点。"),
    )
    conflicts = detect_conflicts(chunks, min_similarity=0.6)
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.reason == "polarity"
    assert {conflict.left.chunk_id, conflict.right.chunk_id} == {"chk_1", "chk_2"}
    assert conflict.similarity >= 0.6


def test_detect_numeric_conflict_and_ignore_same_polarity():
    chunks = (
        _chunk("chk_1", "doc_1", "报销审批时限为30日内。"),
        _chunk("chk_2", "doc_2", "报销审批时限为7日内。"),
        _chunk("chk_3", "doc_3", "员工可以申请年假。"),
        _chunk("chk_4", "doc_4", "员工可以申请调休。"),
    )
    conflicts = detect_conflicts(chunks, min_similarity=0.6)
    assert len(conflicts) == 1
    assert conflicts[0].reason == "numeric"
    assert {conflicts[0].left.chunk_id, conflicts[0].right.chunk_id} == {"chk_1", "chk_2"}


def test_detect_conflicts_requires_min_similarity_and_limit():
    chunks = (
        _chunk("chk_1", "doc_1", "员工出差允许乘坐高铁。"),
        _chunk("chk_2", "doc_2", "员工出差不得乘坐高铁。"),
    )
    assert detect_conflicts(chunks, min_similarity=1.01) == ()
    assert len(detect_conflicts(chunks, min_similarity=0.1, limit=1)) == 1


class _Repo:
    def __init__(self, chunks: tuple[ConflictChunk, ...]) -> None:
        self.chunks = chunks
        self.calls: list[tuple[str, int]] = []

    async def load_chunks(self, tenant_id: str, *, limit: int = 500):  # noqa: ANN201
        self.calls.append((tenant_id, limit))
        return self.chunks


async def _call(app, method, path, *, headers=None, query=b"", body=b""):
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


async def test_conflicts_service_and_api():
    repo = _Repo(
        (
            _chunk("chk_1", "doc_1", "员工出差可以乘坐高铁。", "差旅制度A"),
            _chunk("chk_2", "doc_2", "员工出差禁止乘坐高铁。", "差旅制度B"),
        )
    )
    service = ConflictDetectionService(repo)
    report = await service.report("t1", min_similarity=0.6, limit=10)
    assert report.scanned_chunks == 2
    assert len(report.conflicts) == 1
    assert repo.calls == [("t1", 500)]

    app = create_admin_conflicts_app(service)
    status, payload = await _call(
        app, "GET", "/admin/conflicts", headers=_headers(), query=b"min_similarity=0.5&limit=5"
    )
    assert status == 200
    assert payload["scanned_chunks"] == 2
    assert payload["conflicts"][0]["reason"] == "polarity"
    assert payload["conflicts"][0]["left"]["title"] == "差旅制度A"

    status, _ = await _call(
        app, "GET", "/admin/conflicts", headers=_headers(), query=b"min_similarity=2"
    )
    assert status == 400
    status, _ = await _call(app, "GET", "/admin/conflicts")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/conflicts", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    with pytest.raises(ValueError):
        await service.report("t1", limit=0)
