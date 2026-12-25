"""组合根：把环境配置装配成可运行的服务对象。

所有工厂都显式接收 `environ`，不在模块导入时读取环境；未配置的能力
保持显式缺省（例如无 KMS 就不启用 KMS 路径），不静默降级安全边界。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace
from typing import cast

from kb.api.admin_app import create_admin_app
from kb.api.admin_sources import SourceRegistryLike
from kb.api.answer_access import AnswerAccessService, PostgresAnswerAccessRepository
from kb.api.app import ASGIApp, create_app
from kb.api.channel_outbound import build_channel_senders_from_env
from kb.api.chat_service import ChatService, retain_raw_questions_from_env
from kb.api.frontend import compose_web_app
from kb.api.session_export import PostgresSessionExportRepository, SessionExportService
from kb.api.user_library import PostgresUserLibraryRepository, UserLibraryService
from kb.audit.writer import build_audit_store_from_env
from kb.compliance.backup import BackupRotation, build_backup_rotation_from_env
from kb.compliance.backup_adapters import CatalogDependencies, UrllibHttpTransport
from kb.compliance.backup_runtime import PolicyBackupRotation
from kb.compliance.backup_s3 import build_s3_transport_from_env
from kb.compliance.crypto import KeyManager
from kb.compliance.erasure import DocumentErasureService, PostgresErasureRepository
from kb.compliance.kms import KmsKeyManager, PostgresSubjectKeyStore
from kb.compliance.kms_vault import build_kms_from_env
from kb.compliance.pii import subject_key
from kb.compliance.restriction import RestrictionService
from kb.compliance.subject_index import PostgresSubjectIndexer
from kb.database import Database, dsn_from_env
from kb.generation.answer_service import AnswerService
from kb.governance.ai_compliance import AiComplianceService
from kb.governance.ai_filing import AiFilingService, PostgresFilingSourceRepository
from kb.governance.answer_explain import (
    AnswerExplainService,
    PostgresAnswerExplainRepository,
)
from kb.governance.conflict_detection import (
    ConflictDetectionService,
    PostgresConflictRepository,
)
from kb.governance.content_safety import ContentSafetyService
from kb.governance.curated_qa import CuratedQaService, PostgresCuratedQaRepository
from kb.governance.deletion_observability import (
    DeletionObservabilityService,
    PostgresDeletionObservabilityRepository,
)
from kb.governance.evaluation_ops import (
    EvaluationRunner,
    EvaluationService,
    PostgresEvaluationRepository,
)
from kb.governance.feedback import FeedbackService, PostgresFeedbackRepository
from kb.governance.human_intervention import (
    HumanInterventionService,
    PostgresTakedownRepository,
)
from kb.governance.knowledge_gaps import (
    KnowledgeGapService,
    PostgresKnowledgeGapRepository,
)
from kb.governance.observability import (
    ObservabilityService,
    PostgresObservabilityRepository,
)
from kb.governance.online_review import (
    OnlineSamplingService,
    PostgresOnlineReviewRepository,
)
from kb.governance.operations_dashboard import (
    OperationsDashboardService,
    PostgresOperationsDashboardRepository,
)
from kb.governance.privacy_settings import PrivacySettingsService
from kb.governance.resource_isolation import ResourceIsolationService
from kb.governance.retrieval_settings import RetrievalSettingsService
from kb.governance.settings_service import BackupSettingsService
from kb.governance.settings_store import PostgresSettingsStore
from kb.governance.slo import SloService
from kb.governance.system_monitor import (
    PostgresSystemMonitorRepository,
    SystemMonitorService,
)
from kb.governance.tracing import (
    PostgresTraceStore,
    QueryTracer,
    StructuredLogLogger,
    TraceQueryService,
)
from kb.governance.usage_analytics import (
    PostgresUsageAnalyticsRepository,
    UsageAnalyticsService,
)
from kb.governance.vector_health import (
    MemoryVectorHealthProbe,
    QdrantVectorHealthProbe,
    UrllibQdrantHealthTransport,
    VectorHealthService,
)
from kb.identity.repository import DEFAULT_TENANT
from kb.indexing.document_admin import DocumentAdminService
from kb.indexing.document_rerun import SingleDocumentRerunner
from kb.indexing.document_upload import DocumentUploadService
from kb.indexing.embedding import build_embedder_from_env
from kb.indexing.raw_store import RawObjectStore, build_raw_store_from_env
from kb.indexing.store import PostgresDocumentStore
from kb.indexing.vector_store import (
    InMemoryVectorStore,
    QdrantVectorStore,
    VectorStore,
)
from kb.ingestion.source_authorization import PostgresSourceAuthorizationChecker
from kb.ingestion.source_registry import PostgresSourceRegistry
from kb.retrieval.cache import QueryCache, build_query_cache_from_env
from kb.retrieval.models import RetrievalConfig
from kb.retrieval.pg_adapters import HybridRetrievalService, load_audience_allowlist
from kb.retrieval.query_expansion import build_glossary_from_env
from kb.retrieval.rerank import build_reranker_from_env


def build_subject_indexer_from_env(
    environ: Mapping[str, str] | None = None,
) -> PostgresSubjectIndexer | None:
    """主体索引需要 pepper；未配置即返回 None（不写索引，T-1 召回下降）。"""
    env = os.environ if environ is None else environ
    pepper = env.get("KB_SUPPRESSION_PEPPER") or env.get("KB_AUDIT_PII_PEPPER")
    if not pepper:
        return None
    return PostgresSubjectIndexer(pepper)


def build_key_manager_from_env(
    dsn: str | None = None, environ: Mapping[str, str] | None = None
) -> KeyManager | None:
    """配置了 KB_KMS_PROVIDER 才启用 KMS；否则返回 None（不假装已加密）。"""
    env = os.environ if environ is None else environ
    if not env.get("KB_KMS_PROVIDER", "").strip():
        return None
    return KmsKeyManager(build_kms_from_env(env), PostgresSubjectKeyStore(dsn))


def build_vector_store_from_env(
    environ: Mapping[str, str] | None = None,
) -> VectorStore:
    env = os.environ if environ is None else environ
    provider = env.get("KB_VECTOR_STORE", "").strip().lower()
    if provider in {"", "memory"}:
        return InMemoryVectorStore()
    if provider == "qdrant":
        return QdrantVectorStore(env.get("KB_QDRANT_URL") or "http://localhost:6333")
    raise ValueError(f"未知 KB_VECTOR_STORE：{provider}")


def build_hybrid_retrieval_service_from_env(
    *,
    dsn: str | None = None,
    tenant_id: str = DEFAULT_TENANT,
    collection: str | None = None,
    config: RetrievalConfig | None = None,
    environ: Mapping[str, str] | None = None,
    query_cache: QueryCache | None = None,
) -> HybridRetrievalService:
    """装配异步混合检索服务。

    检索缓存与删除链路共用 `KB_QUERY_CACHE`；`KB_RERANK_ENABLED` 是重排的总开关：
    开启时同时注入重排器并把 `RetrievalConfig.rerank_enabled` 拉起（缺模型直接报错）；
    未开启时不注入重排器，配置要求重排器却缺失时由构造报错，不静默无重排。
    """
    env = os.environ if environ is None else environ
    resolved_dsn = dsn or dsn_from_env()
    db = Database(resolved_dsn)
    reranker = build_reranker_from_env(env)
    if config is None:
        config = RetrievalConfig(
            audience_allowlist=load_audience_allowlist(db, tenant_id),
            rerank_enabled=reranker is not None,
        )
    elif reranker is not None and not config.rerank_enabled:
        config = replace(config, rerank_enabled=True)
    return HybridRetrievalService(
        db,
        build_vector_store_from_env(env),
        build_embedder_from_env(env),
        tenant_id=tenant_id,
        collection=collection or env.get("KB_COLLECTION") or "kb_chunks",
        config=config,
        cache=(
            query_cache
            if query_cache is not None
            else build_query_cache_from_env(resolved_dsn, env)
        ),
        reranker=reranker,
        settings=RetrievalSettingsService(PostgresSettingsStore(resolved_dsn)),
    )


def build_chat_service_from_env(
    answers: AnswerService,
    *,
    dsn: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> ChatService:
    env = os.environ if environ is None else environ
    resolved_dsn = dsn or dsn_from_env()
    audit_store = build_audit_store_from_env(dsn, env)
    settings_store = PostgresSettingsStore(resolved_dsn)
    return ChatService(
        answers,
        audit=audit_store,
        dsn=resolved_dsn,
        subject_indexer=build_subject_indexer_from_env(env),
        glossary=build_glossary_from_env(env),
        retrieval_settings=RetrievalSettingsService(settings_store),
        retain_raw_questions=retain_raw_questions_from_env(env),
        privacy_settings=PrivacySettingsService(settings_store, audit=audit_store),
        content_safety=ContentSafetyService(settings_store),
        curated_qa=CuratedQaService(PostgresCuratedQaRepository(resolved_dsn), audit=audit_store),
        ai_compliance=AiComplianceService(settings_store, audit=audit_store),
        human_intervention=HumanInterventionService(
            PostgresTakedownRepository(resolved_dsn),
            settings=settings_store,
            audit=audit_store,
        ),
        tracer=QueryTracer(
            store=PostgresTraceStore(resolved_dsn),
            logger=StructuredLogLogger(),
        ),
        online_review=OnlineSamplingService(
            PostgresOnlineReviewRepository(resolved_dsn),
            settings=settings_store,
            audit=audit_store,
        ),
    )


def build_admin_app_from_env(
    *,
    dsn: str | None = None,
    environ: Mapping[str, str] | None = None,
    document_rerunner: SingleDocumentRerunner | None = None,
    eval_runner: EvaluationRunner | None = None,
    query_cache: QueryCache | None = None,
) -> ASGIApp:
    """装配统一管理面应用（所有管理子模块挂到同一 ASGI 路由）。"""
    env = os.environ if environ is None else environ
    resolved_dsn = dsn or dsn_from_env()
    settings_store = PostgresSettingsStore(resolved_dsn)
    audit_store = build_audit_store_from_env(resolved_dsn, env)
    cache = (
        query_cache if query_cache is not None else build_query_cache_from_env(resolved_dsn, env)
    )
    documents = DocumentAdminService(
        resolved_dsn,
        vector_store=build_vector_store_from_env(env),
        query_cache=cache,
        collection=env.get("KB_COLLECTION") or "kb_chunks",
        rerunner=document_rerunner,
    )
    upload = DocumentUploadService(
        resolved_dsn,
        vector_store=build_vector_store_from_env(env),
        embedder=(build_embedder_from_env(env) if env.get("KB_EMBEDDER", "").strip() else None),
        collection=env.get("KB_COLLECTION") or "kb_chunks",
        authorization=PostgresSourceAuthorizationChecker(resolved_dsn),
        raw_store=build_raw_store_from_env(env),
        audit=audit_store,
        query_cache=cache,
    )
    return create_admin_app(
        sources=cast(SourceRegistryLike, PostgresSourceRegistry(resolved_dsn)),
        documents=documents,
        upload=upload,
        backup=BackupSettingsService(settings_store, audit=audit_store),
        retrieval=RetrievalSettingsService(settings_store),
        content_safety=ContentSafetyService(settings_store),
        privacy=PrivacySettingsService(settings_store, audit=audit_store),
        feedback=FeedbackService(PostgresFeedbackRepository(resolved_dsn), audit=audit_store),
        curated_qa=CuratedQaService(PostgresCuratedQaRepository(resolved_dsn), audit=audit_store),
        usage=UsageAnalyticsService(PostgresUsageAnalyticsRepository(resolved_dsn)),
        monitor=SystemMonitorService(PostgresSystemMonitorRepository(resolved_dsn)),
        gaps=KnowledgeGapService(PostgresKnowledgeGapRepository(resolved_dsn)),
        conflicts=ConflictDetectionService(PostgresConflictRepository(resolved_dsn)),
        evaluation=EvaluationService(
            PostgresEvaluationRepository(resolved_dsn), runner=eval_runner
        ),
        observability=ObservabilityService(
            PostgresObservabilityRepository(resolved_dsn), settings=settings_store
        ),
        compliance=AiComplianceService(settings_store, audit=audit_store),
        explain=AnswerExplainService(PostgresAnswerExplainRepository(resolved_dsn)),
        intervention=HumanInterventionService(
            PostgresTakedownRepository(resolved_dsn),
            settings=settings_store,
            audit=audit_store,
        ),
        filing=AiFilingService(
            settings_store,
            PostgresFilingSourceRepository(resolved_dsn),
            audit=audit_store,
        ),
        traces=TraceQueryService(PostgresTraceStore(resolved_dsn)),
        deletion=DeletionObservabilityService(
            PostgresDeletionObservabilityRepository(resolved_dsn)
        ),
        operations=OperationsDashboardService(
            PostgresOperationsDashboardRepository(resolved_dsn),
            gaps=KnowledgeGapService(PostgresKnowledgeGapRepository(resolved_dsn)),
        ),
        slo=SloService(PostgresObservabilityRepository(resolved_dsn), settings=settings_store),
        vector_health=VectorHealthService(
            QdrantVectorHealthProbe(
                UrllibQdrantHealthTransport(env.get("KB_QDRANT_URL") or "http://localhost:6333")
            )
            if env.get("KB_VECTOR_STORE", "").strip().lower() == "qdrant"
            else MemoryVectorHealthProbe()
        ),
        review=OnlineSamplingService(
            PostgresOnlineReviewRepository(resolved_dsn),
            settings=settings_store,
            audit=audit_store,
        ),
        resource_isolation=ResourceIsolationService(settings_store),
    )


def build_feedback_service_from_env(
    *,
    dsn: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> FeedbackService:
    env = os.environ if environ is None else environ
    resolved_dsn = dsn or dsn_from_env()
    return FeedbackService(
        PostgresFeedbackRepository(resolved_dsn),
        audit=build_audit_store_from_env(resolved_dsn, env),
    )


def build_app_from_env(
    answers: AnswerService,
    *,
    dsn: str | None = None,
    retrieval: HybridRetrievalService | None = None,
    environ: Mapping[str, str] | None = None,
) -> ASGIApp:
    env = os.environ if environ is None else environ
    resolved_dsn = dsn or dsn_from_env()
    return create_app(
        build_chat_service_from_env(answers, dsn=resolved_dsn, environ=env),
        retrieval=retrieval,
        feedback=build_feedback_service_from_env(dsn=resolved_dsn, environ=env),
        observability=ObservabilityService(
            PostgresObservabilityRepository(resolved_dsn),
            settings=PostgresSettingsStore(resolved_dsn),
        ),
        ai_compliance=AiComplianceService(
            PostgresSettingsStore(resolved_dsn),
            audit=build_audit_store_from_env(resolved_dsn, env),
        ),
        answer_access=AnswerAccessService(PostgresAnswerAccessRepository(resolved_dsn)),
        user_library=UserLibraryService(PostgresUserLibraryRepository(resolved_dsn)),
        channel_senders=build_channel_senders_from_env(env),
        session_export=SessionExportService(PostgresSessionExportRepository(resolved_dsn)),
        channel_signature_env=env,
    )


def build_web_app_from_env(
    answers: AnswerService,
    *,
    dsn: str | None = None,
    retrieval: HybridRetrievalService | None = None,
    environ: Mapping[str, str] | None = None,
    query_cache: QueryCache | None = None,
) -> ASGIApp:
    """组合用户 API、管理 API 与已构建前端静态资源（`KB_WEB_DIST`，默认 `web/dist`）。"""
    env = os.environ if environ is None else environ
    resolved_dsn = dsn or dsn_from_env()
    user_app = build_app_from_env(answers, dsn=resolved_dsn, retrieval=retrieval, environ=env)
    admin_app = build_admin_app_from_env(dsn=resolved_dsn, environ=env, query_cache=query_cache)
    dist_dir = env.get("KB_WEB_DIST") or "web/dist"
    return compose_web_app(user_app=user_app, admin_app=admin_app, dist_dir=dist_dir)


def build_document_erasure_service_from_env(
    *,
    dsn: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> DocumentErasureService:
    env = os.environ if environ is None else environ
    pepper = env.get("KB_SUPPRESSION_PEPPER")
    if not pepper:
        raise ValueError("删除链路需要 KB_SUPPRESSION_PEPPER 计算抑制键")
    resolved_dsn = dsn or dsn_from_env()
    return DocumentErasureService(
        PostgresErasureRepository(resolved_dsn),
        PostgresDocumentStore(resolved_dsn),
        build_vector_store_from_env(env),
        build_query_cache_from_env(resolved_dsn, env),
        scope_key_hasher=lambda value: subject_key(value, pepper),
        collection=env.get("KB_COLLECTION") or "kb_chunks",
        restrictions=RestrictionService(resolved_dsn),
        backup=build_backup_rotation_for_tenant(resolved_dsn, env),
        raw_store=build_raw_store_from_env(env),
    )


def build_catalog_dependencies_from_env(
    environ: Mapping[str, str] | None = None,
) -> CatalogDependencies:
    """凭据只从部署环境装配；未配置的通道保持 None，由适配器显式报错。"""
    env = os.environ if environ is None else environ
    s3_transport = None
    if env.get("KB_S3_ENDPOINT") and env.get("KB_S3_ACCESS_KEY_ID"):
        s3_transport = build_s3_transport_from_env(env)
    http_transport = None
    base_url = env.get("KB_BACKUP_HTTP_BASE_URL", "").strip()
    if base_url:
        token = env.get("KB_BACKUP_HTTP_TOKEN", "").strip()
        headers = {"Authorization": f"Bearer {token}"} if token else None
        http_transport = UrllibHttpTransport(base_url, headers)
    return CatalogDependencies(
        http_transport=http_transport,
        s3_transport=s3_transport,
    )


def build_backup_rotation_for_tenant(
    dsn: str | None = None, environ: Mapping[str, str] | None = None
) -> BackupRotation:
    env = os.environ if environ is None else environ
    return PolicyBackupRotation(
        PostgresSettingsStore(dsn or dsn_from_env()),
        build_catalog_dependencies_from_env(env),
    )


def build_raw_store(environ: Mapping[str, str] | None = None) -> RawObjectStore | None:
    return build_raw_store_from_env(environ)


def build_backup_rotation(environ: Mapping[str, str] | None = None) -> BackupRotation:
    return build_backup_rotation_from_env(environ)


__all__ = [
    "build_admin_app_from_env",
    "build_app_from_env",
    "build_backup_rotation",
    "build_backup_rotation_for_tenant",
    "build_catalog_dependencies_from_env",
    "build_chat_service_from_env",
    "build_document_erasure_service_from_env",
    "build_feedback_service_from_env",
    "build_hybrid_retrieval_service_from_env",
    "build_key_manager_from_env",
    "build_web_app_from_env",
    "build_raw_store",
    "build_subject_indexer_from_env",
    "build_vector_store_from_env",
]
