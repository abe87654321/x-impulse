"""统一管理面 ASGI 入口。

把各 `create_admin_*_app` 组合到同一个路由：按路径分发到对应子应用；
未配置的服务返回 404（不泄露内部依赖）。`/admin/sources/{id}/takedown`
属于文档管理子应用，优先于知识源管理匹配。
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from kb.api.admin_compliance import create_admin_compliance_app
from kb.api.admin_conflicts import create_admin_conflicts_app
from kb.api.admin_content_safety import create_admin_content_safety_app
from kb.api.admin_curated_qa import create_admin_curated_qa_app
from kb.api.admin_deletion import create_admin_deletion_app
from kb.api.admin_documents import (
    DocumentAdminLike,
    DocumentUploadLike,
    create_admin_documents_app,
)
from kb.api.admin_eval import create_admin_eval_app
from kb.api.admin_explain import create_admin_explain_app
from kb.api.admin_feedback import create_admin_feedback_app
from kb.api.admin_filing import create_admin_filing_app
from kb.api.admin_gaps import create_admin_gaps_app
from kb.api.admin_intervention import create_admin_intervention_app
from kb.api.admin_monitor import create_admin_monitor_app
from kb.api.admin_observability import create_admin_observability_app
from kb.api.admin_operations import create_admin_operations_app
from kb.api.admin_privacy import create_admin_privacy_app
from kb.api.admin_resource_isolation import create_admin_resource_isolation_app
from kb.api.admin_retrieval import create_admin_retrieval_app
from kb.api.admin_review import create_admin_review_app
from kb.api.admin_settings import create_admin_settings_app
from kb.api.admin_slo import create_admin_slo_app
from kb.api.admin_sources import SourceRegistryLike, create_admin_sources_app
from kb.api.admin_traces import create_admin_traces_app
from kb.api.admin_usage import create_admin_usage_app
from kb.api.admin_vector_health import create_admin_vector_health_app
from kb.governance.ai_compliance import AiComplianceService
from kb.governance.ai_filing import AiFilingService
from kb.governance.answer_explain import AnswerExplainService
from kb.governance.conflict_detection import ConflictDetectionService
from kb.governance.content_safety import ContentSafetyService
from kb.governance.curated_qa import CuratedQaService
from kb.governance.deletion_observability import DeletionObservabilityService
from kb.governance.evaluation_ops import EvaluationService
from kb.governance.feedback import FeedbackService
from kb.governance.human_intervention import HumanInterventionService
from kb.governance.knowledge_gaps import KnowledgeGapService
from kb.governance.observability import ObservabilityService
from kb.governance.online_review import OnlineSamplingService
from kb.governance.operations_dashboard import OperationsDashboardService
from kb.governance.privacy_settings import PrivacySettingsService
from kb.governance.resource_isolation import ResourceIsolationService
from kb.governance.retrieval_settings import RetrievalSettingsService
from kb.governance.settings_service import BackupSettingsService
from kb.governance.slo import SloService
from kb.governance.system_monitor import SystemMonitorService
from kb.governance.tracing import TraceQueryService
from kb.governance.usage_analytics import UsageAnalyticsService
from kb.governance.vector_health import VectorHealthService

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
    ("resource_isolation", _is_prefix("/admin/settings/resource-isolation")),
    ("feedback", _is_prefix("/admin/feedback")),
    ("curated_qa", _is_prefix("/admin/curated-qa")),
    ("usage", _is_prefix("/admin/usage")),
    ("monitor", _is_prefix("/admin/monitor")),
    ("gaps", _is_prefix("/admin/knowledge-gaps")),
    ("conflicts", _is_prefix("/admin/conflicts")),
    ("evaluation", _is_prefix("/admin/eval")),
    ("slo", _is_prefix("/admin/observability/slo")),
    ("vector_health", _is_prefix("/admin/observability/vector-health")),
    ("observability", _is_prefix("/admin/observability")),
    ("filing", _is_prefix("/admin/compliance/filing")),
    ("compliance", _is_prefix("/admin/compliance")),
    ("explain", lambda p: p.startswith("/admin/answers/") and p.endswith("/explain")),
    ("intervention", _is_prefix("/admin/intervention")),
    ("traces", _is_prefix("/admin/traces")),
    ("deletion", _is_prefix("/admin/deletion")),
    ("operations", _is_prefix("/admin/operations")),
    ("review", _is_prefix("/admin/review")),
)


def compose_admin_apps(apps: Mapping[str, ASGIApp]) -> ASGIApp:
    """把已构造的管理面子应用按路径表组合成单一 ASGI app。"""
    routes: list[tuple[PathMatcher, ASGIApp]] = [
        (matcher, apps[name]) for name, matcher in ROUTE_MATCHERS if name in apps
    ]

    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        if method == "GET" and path in {"/admin", "/admin/ui"}:
            await _html(send, NAV_HTML)
            return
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
    upload: DocumentUploadLike | None = None,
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
    evaluation: EvaluationService | None = None,
    observability: ObservabilityService | None = None,
    compliance: AiComplianceService | None = None,
    explain: AnswerExplainService | None = None,
    intervention: HumanInterventionService | None = None,
    filing: AiFilingService | None = None,
    traces: TraceQueryService | None = None,
    deletion: DeletionObservabilityService | None = None,
    operations: OperationsDashboardService | None = None,
    slo: SloService | None = None,
    vector_health: VectorHealthService | None = None,
    review: OnlineSamplingService | None = None,
    resource_isolation: ResourceIsolationService | None = None,
) -> ASGIApp:
    """构造统一管理面应用；未传入的服务对应路径返回 404。"""
    apps: dict[str, ASGIApp] = {}
    if sources is not None:
        apps["sources"] = create_admin_sources_app(sources)
    if documents is not None:
        apps["documents"] = create_admin_documents_app(documents, upload=upload)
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
    if evaluation is not None:
        apps["evaluation"] = create_admin_eval_app(evaluation)
    if observability is not None:
        apps["observability"] = create_admin_observability_app(observability)
    if compliance is not None:
        apps["compliance"] = create_admin_compliance_app(compliance)
    if explain is not None:
        apps["explain"] = create_admin_explain_app(explain)
    if intervention is not None:
        apps["intervention"] = create_admin_intervention_app(intervention)
    if filing is not None:
        apps["filing"] = create_admin_filing_app(filing)
    if traces is not None:
        apps["traces"] = create_admin_traces_app(traces)
    if deletion is not None:
        apps["deletion"] = create_admin_deletion_app(deletion)
    if operations is not None:
        apps["operations"] = create_admin_operations_app(operations)
    if slo is not None:
        apps["slo"] = create_admin_slo_app(slo)
    if vector_health is not None:
        apps["vector_health"] = create_admin_vector_health_app(vector_health)
    if review is not None:
        apps["review"] = create_admin_review_app(review)
    if resource_isolation is not None:
        apps["resource_isolation"] = create_admin_resource_isolation_app(resource_isolation)
    return compose_admin_apps(apps)


async def _html(send: Send, content: str) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/html; charset=utf-8")],
        }
    )
    await send({"type": "http.response.body", "body": content.encode("utf-8")})


NAV_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>管理后台</title>
<style>body{font-family:sans-serif;margin:16px;max-width:960px}
section{margin:12px 0}li{margin:4px 0}
code{background:#f4f4f4;padding:1px 4px}</style></head>
<body>
<h1>管理后台（FR-08）</h1>
<p>统一管理面入口：以下页面与接口共享同一身份约定
（<code>x-principal-id</code> / <code>x-roles</code> / <code>x-tenant-id</code>），
管理动作不接受 Agent 执行。</p>
<section>
<h2>可视化页面</h2>
<ul>
  <li><a href="/admin/settings/retrieval/ui">检索与生成参数配置 / 术语表 / 灰度发布</a>
      （<code>GET/PUT /admin/settings/retrieval</code>）</li>
  <li><a href="/admin/usage/ui">用量分析看板</a>（<code>GET /admin/usage</code>）</li>
  <li><a href="/v1/retrieval/diagnostics/ui">检索诊断面板</a>
      （<code>POST /v1/retrieval/diagnostics</code>）</li>
</ul>
</section>
<section>
<h2>管理 API</h2>
<ul>
  <li><a href="/admin/sources">知识源管理</a>（<code>/admin/sources</code>）</li>
  <li><a href="/admin/documents">文档管理与单篇重跑/一键屏蔽</a>
      （<code>/admin/documents</code>）</li>
  <li><a href="/admin/feedback">反馈处理</a>（<code>/admin/feedback</code>）</li>
  <li><a href="/admin/curated-qa">精选问答管理</a>（<code>/admin/curated-qa</code>）</li>
  <li><a href="/admin/monitor">系统监控</a>（<code>/admin/monitor</code>）</li>
  <li><a href="/admin/knowledge-gaps">知识盲区报告</a>（<code>/admin/knowledge-gaps</code>）</li>
  <li><a href="/admin/conflicts">冲突检测报告</a>（<code>/admin/conflicts</code>）</li>
  <li>备份设置（<code>/admin/settings/backup</code>）</li>
  <li>隐私设置（<code>/admin/settings/privacy</code>）</li>
  <li>敏感词管理（<code>/admin/settings/content-safety</code>）</li>
</ul>
</section>
</body>
</html>
"""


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
    "NAV_HTML",
    "ROUTE_MATCHERS",
    "compose_admin_apps",
    "create_admin_app",
]
