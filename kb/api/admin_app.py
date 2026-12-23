"""统一管理面 ASGI 入口。

把各 `create_admin_*_app` 组合到同一个路由：按路径分发到对应子应用；
未配置的服务返回 404（不泄露内部依赖）。`/admin/sources/{id}/takedown`
属于文档管理子应用，优先于知识源管理匹配。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from kb.api.admin_conflicts import create_admin_conflicts_app
from kb.api.admin_content_safety import create_admin_content_safety_app
from kb.api.admin_curated_qa import create_admin_curated_qa_app
from kb.api.admin_documents import DocumentAdminLike, create_admin_documents_app
from kb.api.admin_feedback import create_admin_feedback_app
from kb.api.admin_gaps import create_admin_gaps_app
from kb.api.admin_monitor import create_admin_monitor_app
from kb.api.admin_privacy import create_admin_privacy_app
from kb.api.admin_retrieval import create_admin_retrieval_app
from kb.api.admin_settings import create_admin_settings_app
from kb.api.admin_sources import SourceRegistryLike, create_admin_sources_app
from kb.api.admin_usage import create_admin_usage_app
from kb.governance.conflict_detection import ConflictDetectionService
from kb.governance.content_safety import ContentSafetyService
from kb.governance.curated_qa import CuratedQaService
from kb.governance.feedback import FeedbackService
from kb.governance.knowledge_gaps import KnowledgeGapService
from kb.governance.privacy_settings import PrivacySettingsService
from kb.governance.retrieval_settings import RetrievalSettingsService
from kb.governance.settings_service import BackupSettingsService
from kb.governance.system_monitor import SystemMonitorService
from kb.governance.usage_analytics import UsageAnalyticsService

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]
PathMatcher = Callable[[str], bool]


def _is_documents(path: str) -> bool:
    return (
        path == "/admin/documents"
        or path.startswith("/admin/documents/")
        or (path.startswith("/admin/sources/") and path.endswith("/takedown"))
    )


def _is_sources(path: str) -> bool:
    return path == "/admin/sources" or path.startswith("/admin/sources/")


def _is_prefix(base: str) -> PathMatcher:
    def match(path: str) -> bool:
        return path == base or path.startswith(base + "/")

    return match


ROUTE_MATCHERS: tuple[tuple[str, PathMatcher], ...] = (
    ("documents", _is_documents),
    ("sources", _is_sources),
    ("backup", _is_prefix("/admin/settings/backup")),
    ("retrieval", _is_prefix("/admin/settings/retrieval")),
    ("content_safety", _is_prefix("/admin/settings/content-safety")),
    ("privacy", _is_prefix("/admin/settings/privacy")),
    ("feedback", _is_prefix("/admin/feedback")),
    ("curated_qa", _is_prefix("/admin/curated-qa")),
    ("usage", _is_prefix("/admin/usage")),
    ("monitor", _is_prefix("/admin/monitor")),
    ("gaps", _is_prefix("/admin/knowledge-gaps")),
    ("conflicts", _is_prefix("/admin/conflicts")),
)


def compose_admin_apps(apps: Mapping[str, ASGIApp]) -> ASGIApp:
    """把已构造的管理面子应用按路径表组合成单一 ASGI app。"""
    routes: list[tuple[PathMatcher, ASGIApp]] = [
        (matcher, apps[name]) for name, matcher in ROUTE_MATCHERS if name in apps
    ]

    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        path = scope.get("path", "/")
        for matcher, sub_app in routes:
            if matcher(path):
                await sub_app(scope, receive, send)
                return
        await _json(send, 404, {"error": "not_found"})

    return app


def create_admin_app(
    *,
    sources: SourceRegistryLike | None = None,
    documents: DocumentAdminLike | None = None,
    backup: BackupSettingsService | None = None,
    retrieval: RetrievalSettingsService | None = None,
    content_safety: ContentSafetyService | None = None,
    privacy: PrivacySettingsService | None = None,
    feedback: FeedbackService | None = None,
    curated_qa: CuratedQaService | None = None,
    usage: UsageAnalyticsService | None = None,
    monitor: SystemMonitorService | None = None,
    gaps: KnowledgeGapService | None = None,
    conflicts: ConflictDetectionService | None = None,
) -> ASGIApp:
    """构造统一管理面应用；未传入的服务对应路径返回 404。"""
    apps: dict[str, ASGIApp] = {}
    if sources is not None:
        apps["sources"] = create_admin_sources_app(sources)
    if documents is not None:
        apps["documents"] = create_admin_documents_app(documents)
    if backup is not None:
        apps["backup"] = create_admin_settings_app(backup)
    if retrieval is not None:
        apps["retrieval"] = create_admin_retrieval_app(retrieval)
    if content_safety is not None:
        apps["content_safety"] = create_admin_content_safety_app(content_safety)
    if privacy is not None:
        apps["privacy"] = create_admin_privacy_app(privacy)
    if feedback is not None:
        apps["feedback"] = create_admin_feedback_app(feedback)
    if curated_qa is not None:
        apps["curated_qa"] = create_admin_curated_qa_app(curated_qa)
    if usage is not None:
        apps["usage"] = create_admin_usage_app(usage)
    if monitor is not None:
        apps["monitor"] = create_admin_monitor_app(monitor)
    if gaps is not None:
        apps["gaps"] = create_admin_gaps_app(gaps)
    if conflicts is not None:
        apps["conflicts"] = create_admin_conflicts_app(conflicts)
    return compose_admin_apps(apps)


async def _json(send: Send, status: int, payload: Mapping[str, object]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": body})


__all__ = [
    "ASGIApp",
    "ROUTE_MATCHERS",
    "compose_admin_apps",
    "create_admin_app",
]
