"""管理面文档 API：浏览、查看 chunk、文档/知识源屏蔽（FR-08-02/08-03）。"""

from __future__ import annotations

import json

from kb.api.admin_documents import create_admin_documents_app
from kb.indexing.document_admin import (
    ChunkDetail,
    DocumentDetail,
    DocumentNotFoundError,
    DocumentRerunResult,
    DocumentSummary,
    RerunFailedError,
    RerunUnavailableError,
)
from kb.indexing.document_upload import DocumentUploadError, UploadResult


def _summary(doc_id: str, *, status: str = "indexed") -> DocumentSummary:
    return DocumentSummary(
        doc_id=doc_id,
        tenant_id="t1",
        source_id="src_1",
        external_id="ext-1",
        title="制度",
        status=status,
        audience="internal_only",
        doc_type="policy",
        department="eng",
        version="1",
        chunk_count=2,
    )


class _FakeAdmin:
    def __init__(self) -> None:
        self.docs = {"doc_1": _summary("doc_1")}

    async def list_documents(self, tenant_id, *, source_id=None, status=None, limit=100, offset=0):  # noqa: ANN001, ANN201
        del limit, offset
        return [
            doc
            for doc in self.docs.values()
            if doc.tenant_id == tenant_id
            and (source_id is None or doc.source_id == source_id)
            and (status is None or doc.status == status)
        ]

    async def get_document(self, tenant_id, doc_id):  # noqa: ANN001, ANN201
        del tenant_id
        doc = self.docs.get(doc_id)
        if doc is None:
            return None
        return DocumentDetail(
            summary=doc,
            chunks=(
                ChunkDetail(
                    chunk_id="chk_1",
                    seq=0,
                    content="内容",
                    content_hash="h",
                    version=1,
                    char_start=0,
                    char_end=2,
                    page_no=None,
                    section_path=None,
                    clause_no=None,
                ),
            ),
        )

    async def takedown_document(self, tenant_id, doc_id):  # noqa: ANN001, ANN201
        del tenant_id
        if doc_id not in self.docs:
            raise DocumentNotFoundError(doc_id)
        self.docs[doc_id] = _summary(doc_id, status="taken_down")
        return self.docs[doc_id]

    async def takedown_source(self, tenant_id, source_id):  # noqa: ANN001, ANN201
        del tenant_id, source_id
        taken = [_summary(k, status="taken_down") for k in self.docs]
        for k in self.docs:
            self.docs[k] = _summary(k, status="taken_down")
        return taken

    async def rerun_document(self, tenant_id, doc_id):  # noqa: ANN001, ANN201
        del tenant_id
        if doc_id not in self.docs:
            raise DocumentNotFoundError(doc_id)
        return DocumentRerunResult(document=self.docs[doc_id], reindex_status="indexed")


class _UnavailableRerunAdmin(_FakeAdmin):
    async def rerun_document(self, tenant_id, doc_id):  # noqa: ANN001, ANN201
        del tenant_id, doc_id
        raise RerunUnavailableError("no rerunner")


class _FailingRerunAdmin(_FakeAdmin):
    async def rerun_document(self, tenant_id, doc_id):  # noqa: ANN001, ANN201
        del tenant_id, doc_id
        raise RerunFailedError("connector down")


async def _call(app, method, path, *, headers=None, body=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": method,
        "path": path,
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
    base = {
        "x-principal-id": "admin",
        "x-roles": "knowledge_admin",
        "x-tenant-id": "t1",
    }
    base.update(extra)
    return base


async def test_admin_documents_list_detail_and_takedown():
    app = create_admin_documents_app(_FakeAdmin())

    status, payload = await _call(app, "GET", "/admin/documents", headers=_headers())
    assert status == 200
    assert [d["doc_id"] for d in payload["documents"]] == ["doc_1"]

    status, payload = await _call(app, "GET", "/admin/documents/doc_1", headers=_headers())
    assert status == 200
    assert payload["document"]["chunks"][0]["chunk_id"] == "chk_1"

    status, payload = await _call(
        app, "POST", "/admin/documents/doc_1/takedown", headers=_headers()
    )
    assert status == 200
    assert payload["document"]["status"] == "taken_down"

    status, payload = await _call(app, "POST", "/admin/sources/src_1/takedown", headers=_headers())
    assert status == 200
    assert payload["documents"][0]["status"] == "taken_down"

    status, _ = await _call(app, "GET", "/admin/documents/missing", headers=_headers())
    assert status == 404
    status, _ = await _call(app, "POST", "/admin/documents/missing/takedown", headers=_headers())
    assert status == 404


async def test_admin_documents_rerun_route_and_errors():
    app = create_admin_documents_app(_FakeAdmin())
    status, payload = await _call(app, "POST", "/admin/documents/doc_1/rerun", headers=_headers())
    assert status == 200
    assert payload["rerun"]["status"] == "indexed"
    assert payload["document"]["doc_id"] == "doc_1"

    status, _ = await _call(app, "POST", "/admin/documents/missing/rerun", headers=_headers())
    assert status == 404

    status, payload = await _call(
        create_admin_documents_app(_UnavailableRerunAdmin()),
        "POST",
        "/admin/documents/doc_1/rerun",
        headers=_headers(),
    )
    assert status == 503
    assert payload["error"] == "rerun_unavailable"

    status, payload = await _call(
        create_admin_documents_app(_FailingRerunAdmin()),
        "POST",
        "/admin/documents/doc_1/rerun",
        headers=_headers(),
    )
    assert status == 502
    assert payload["error"] == "rerun_failed"


async def test_admin_documents_auth_and_agent_restrictions():
    app = create_admin_documents_app(_FakeAdmin())

    status, _ = await _call(app, "GET", "/admin/documents")
    assert status == 401
    status, _ = await _call(
        app, "GET", "/admin/documents", headers=_headers(**{"x-roles": "employee"})
    )
    assert status == 403
    status, payload = await _call(
        app,
        "POST",
        "/admin/documents/doc_1/takedown",
        headers=_headers(**{"x-actor-type": "agent"}),
    )
    assert status == 403
    assert payload["error"] == "agent_execution_forbidden"


class _FakeUpload:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str, str | None]] = []
        self.error: Exception | None = None

    async def upload_document(self, tenant_id, source_id, filename, content, *, mime_type=None):  # noqa: ANN001, ANN201
        self.calls.append((tenant_id, source_id, filename, content, mime_type))
        if self.error is not None:
            raise self.error
        return UploadResult(doc_id="doc_upload", status="indexed", created=True)


async def test_admin_documents_upload_endpoint():
    upload = _FakeUpload()
    app = create_admin_documents_app(_FakeAdmin(), upload=upload)
    body = json.dumps({"source_id": "src_1", "filename": "制度.md", "content": "# 制度"}).encode()

    status, payload = await _call(
        app, "POST", "/admin/documents/upload", headers=_headers(), body=body
    )
    assert status == 200
    assert payload["upload"] == {
        "doc_id": "doc_upload",
        "status": "indexed",
        "created": True,
        "error": None,
    }
    assert upload.calls == [("t1", "src_1", "制度.md", "# 制度", None)]

    upload.error = DocumentUploadError("知识源未登记授权依据")
    status, payload = await _call(
        app, "POST", "/admin/documents/upload", headers=_headers(), body=body
    )
    assert status == 400
    assert payload["error"] == "upload_failed"
    assert "授权依据" in payload["message"]

    status, payload = await _call(
        app,
        "POST",
        "/admin/documents/upload",
        headers=_headers(),
        body=b"{}",
    )
    assert status == 400
    assert payload["error"] == "invalid_request"

    status, payload = await _call(
        create_admin_documents_app(_FakeAdmin()),
        "POST",
        "/admin/documents/upload",
        headers=_headers(),
        body=body,
    )
    assert status == 503
    assert payload["error"] == "upload_unavailable"
