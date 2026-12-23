"""会话导出 —— FR-07-09（Markdown / 可打印 HTML）。

PDF 由浏览器打印 HTML 生成；无额外 PDF 依赖。
"""

from __future__ import annotations

import html
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.api.answer_access import PRIVILEGED_ANSWER_ROLES
from kb.database import dsn_from_env


class SessionExportError(ValueError):
    """导出参数非法。"""


class SessionNotFound(LookupError):
    """会话不存在。"""


class PermissionDenied(PermissionError):
    """无权导出该会话。"""


class SessionExportRepository(Protocol):
    async def load_session(
        self, tenant_id: str, session_id: str
    ) -> dict[str, object] | None: ...


_SESSION_SQL = """
SELECT session_id, principal_id FROM sessions
WHERE tenant_id = $1 AND session_id = $2
"""
_QUERIES_SQL = """
SELECT q.query_id, q.raw_text, q.created_at,
       a.answer_id, a.text AS answer_text, a.refused
FROM queries q
LEFT JOIN LATERAL (
    SELECT a.answer_id, a.text, a.refused
    FROM answers a
    WHERE a.tenant_id = q.tenant_id AND a.query_id = q.query_id
    ORDER BY a.created_at DESC, a.answer_id DESC LIMIT 1
) a ON true
WHERE q.tenant_id = $1 AND q.session_id = $2
ORDER BY q.created_at, q.query_id
"""
_CITATIONS_SQL = """
SELECT answer_id, citation_id, doc_id, chunk_id, section_path, page_no
FROM citations WHERE tenant_id = $1 AND answer_id = ANY($2::text[])
ORDER BY answer_id, sentence_index, citation_id
"""


class PostgresSessionExportRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def load_session(
        self, tenant_id: str, session_id: str
    ) -> dict[str, object] | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            session = await conn.fetchrow(_SESSION_SQL, tenant_id, session_id)
            if session is None:
                return None
            rows = await conn.fetch(_QUERIES_SQL, tenant_id, session_id)
            answer_ids = [
                str(row["answer_id"]) for row in rows if row["answer_id"] is not None
            ]
            citation_rows = (
                await conn.fetch(_CITATIONS_SQL, tenant_id, answer_ids)
                if answer_ids
                else []
            )
        finally:
            await conn.close()
        by_answer: dict[str, list[dict[str, object]]] = {}
        for item in citation_rows:
            by_answer.setdefault(str(item["answer_id"]), []).append(
                {
                    "citation_id": str(item["citation_id"]),
                    "doc_id": None if item["doc_id"] is None else str(item["doc_id"]),
                    "chunk_id": None if item["chunk_id"] is None else str(item["chunk_id"]),
                    "section_path": (
                        None if item["section_path"] is None else str(item["section_path"])
                    ),
                    "page_no": None if item["page_no"] is None else int(item["page_no"]),
                }
            )
        queries = []
        for row in rows:
            answer_id = None if row["answer_id"] is None else str(row["answer_id"])
            queries.append(
                {
                    "question": None if row["raw_text"] is None else str(row["raw_text"]),
                    "query_id": str(row["query_id"]),
                    "answer_id": answer_id,
                    "answer": (
                        None if row["answer_text"] is None else str(row["answer_text"])
                    ),
                    "refused": bool(row["refused"]),
                    "created_at": row["created_at"].isoformat(),
                    "citations": by_answer.get(answer_id or "", []),
                }
            )
        return {
            "principal_id": str(session["principal_id"]),
            "queries": queries,
        }


class SessionExportService:
    def __init__(
        self,
        repository: SessionExportRepository,
        *,
        privileged_roles: frozenset[str] = PRIVILEGED_ANSWER_ROLES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._privileged = privileged_roles
        self._clock = clock or (lambda: datetime.now(UTC))

    async def export(
        self,
        tenant_id: str,
        session_id: str,
        principal_id: str,
        *,
        roles: Sequence[str] = (),
        fmt: str = "markdown",
    ) -> tuple[str, str]:
        if fmt not in {"markdown", "html"}:
            raise SessionExportError("format 只支持 markdown 或 html")
        data = await self._repo.load_session(tenant_id, session_id)
        if data is None:
            raise SessionNotFound(session_id)
        owner = str(data.get("principal_id", ""))
        if owner != principal_id and not any(r in self._privileged for r in roles):
            raise PermissionDenied("仅会话提问人或管理员可导出")
        queries = data.get("queries", [])
        if fmt == "markdown":
            return "text/markdown; charset=utf-8", _render_markdown(session_id, queries)
        return "text/html; charset=utf-8", _render_html(session_id, queries)


def _render_markdown(session_id: str, queries: object) -> str:
    lines = [f"# 会话导出 / Session Export `{session_id}`", ""]
    if not isinstance(queries, list):
        queries = []
    for index, item in enumerate(queries, start=1):
        if not isinstance(item, Mapping):
            continue
        question = item.get("question") or "（提问原文未留存）"
        lines.append(f"## {index}. 问：{question}")
        answer = item.get("answer")
        if answer is None:
            lines.append("")
            lines.append("（无答案记录）")
        elif item.get("refused"):
            lines.append("")
            lines.append(f"拒答：{answer}")
        else:
            lines.append("")
            lines.append(str(answer))
        citations = item.get("citations")
        if isinstance(citations, list) and citations:
            lines.append("")
            lines.append("引用：")
            for citation in citations:
                if not isinstance(citation, Mapping):
                    continue
                lines.append(
                    f"- doc={citation.get('doc_id') or ''} "
                    f"chunk={citation.get('chunk_id') or ''} "
                    f"section={citation.get('section_path') or ''} "
                    f"page={citation.get('page_no') if citation.get('page_no') is not None else ''}"
                )
        lines.append("")
    return "\n".join(lines)


def _render_html(session_id: str, queries: object) -> str:
    blocks: list[str] = []
    if not isinstance(queries, list):
        queries = []
    for index, item in enumerate(queries, start=1):
        if not isinstance(item, Mapping):
            continue
        question = html.escape(str(item.get("question") or "（提问原文未留存）"))
        answer = html.escape(str(item.get("answer") or "（无答案记录）"))
        citations = item.get("citations") or []
        cite_html = "".join(
            f"<li>{html.escape(str(c.get('doc_id') or ''))} "
            f"{html.escape(str(c.get('chunk_id') or ''))}</li>"
            for c in citations
            if isinstance(c, Mapping)
        )
        blocks.append(
            f"<section><h2>{index}. {question}</h2><p>{answer}</p>"
            + (f"<ul>{cite_html}</ul>" if cite_html else "")
            + "</section>"
        )
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>会话导出 {html.escape(session_id)}</title>"
        "<style>body{font-family:sans-serif;margin:24px;max-width:860px}"
        "section{margin:16px 0;border-bottom:1px solid #ddd}</style></head><body>"
        f"<h1>会话导出 / Session Export {html.escape(session_id)}</h1>"
        + "".join(blocks)
        + "</body></html>"
    )


__all__ = [
    "PermissionDenied",
    "PostgresSessionExportRepository",
    "SessionExportError",
    "SessionExportRepository",
    "SessionExportService",
    "SessionNotFound",
]
