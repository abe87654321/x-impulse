"""组合根：环境配置到服务对象的装配。"""

from __future__ import annotations

import pytest

from kb.api.chat_service import ChatService
from kb.assembly import (
    build_admin_app_from_env,
    build_app_from_env,
    build_chat_service_from_env,
    build_document_erasure_service_from_env,
    build_hybrid_retrieval_service_from_env,
    build_key_manager_from_env,
    build_subject_indexer_from_env,
    build_vector_store_from_env,
)
from kb.compliance.erasure import DocumentErasureService
from kb.compliance.kms import KmsKeyManager
from kb.compliance.subject_index import PostgresSubjectIndexer
from kb.indexing.vector_store import InMemoryVectorStore, QdrantVectorStore
from kb.retrieval.cache import InMemoryQueryCache, PostgresQueryCache, build_query_cache_from_env
from kb.retrieval.models import RetrievalConfig
from kb.retrieval.pg_adapters import HybridRetrievalService

DSN = "postgresql://kb:dev@localhost:5433/kb"


class _Answers:
    async def answer(self, ctx, question):  # noqa: ANN001, ANN201
        raise NotImplementedError


def test_subject_indexer_requires_pepper():
    assert build_subject_indexer_from_env({}) is None
    indexer = build_subject_indexer_from_env({"KB_SUPPRESSION_PEPPER": "p"})
    assert isinstance(indexer, PostgresSubjectIndexer)


def test_key_manager_only_when_kms_provider_is_explicit():
    assert build_key_manager_from_env(DSN, {}) is None
    manager = build_key_manager_from_env(
        DSN,
        {
            "KB_KMS_PROVIDER": "vault",
            "KB_VAULT_ADDR": "http://vault:8200",
            "KB_VAULT_TOKEN": "s.test",
        },
    )
    assert isinstance(manager, KmsKeyManager)


def test_vector_store_selection():
    assert isinstance(build_vector_store_from_env({}), InMemoryVectorStore)
    assert isinstance(
        build_vector_store_from_env(
            {"KB_VECTOR_STORE": "qdrant", "KB_QDRANT_URL": "http://qdrant:6333"}
        ),
        QdrantVectorStore,
    )
    with pytest.raises(ValueError):
        build_vector_store_from_env({"KB_VECTOR_STORE": "unknown"})


def test_chat_service_retention_flag_is_explicit_from_env():
    default_service = build_chat_service_from_env(_Answers(), dsn=DSN, environ={})
    kept_service = build_chat_service_from_env(
        _Answers(), dsn=DSN, environ={"KB_RETAIN_RAW_QUESTIONS": "true"}
    )
    assert default_service._retain_raw_questions is False
    assert kept_service._retain_raw_questions is True
    with pytest.raises(ValueError):
        build_chat_service_from_env(
            _Answers(), dsn=DSN, environ={"KB_RETAIN_RAW_QUESTIONS": "maybe"}
        )


def test_chat_service_and_app_are_wired():
    service = build_chat_service_from_env(
        _Answers(),
        dsn=DSN,
        environ={"KB_SUPPRESSION_PEPPER": "p"},
    )
    app = build_app_from_env(_Answers(), dsn=DSN, environ={})

    assert isinstance(service, ChatService)
    assert service._subject_indexer is not None
    assert callable(app)


def test_admin_app_from_env_composes_all_services():
    app = build_admin_app_from_env(
        dsn=DSN,
        environ={"KB_VECTOR_STORE": "memory", "KB_QUERY_CACHE": "memory"},
    )
    assert callable(app)


def test_document_erasure_service_requires_pepper():
    with pytest.raises(ValueError):
        build_document_erasure_service_from_env(dsn=DSN, environ={})
    service = build_document_erasure_service_from_env(
        dsn=DSN,
        environ={
            "KB_SUPPRESSION_PEPPER": "p",
            "KB_VECTOR_STORE": "memory",
            "KB_RAW_OBJECT_STORE": "none",
        },
    )
    assert isinstance(service, DocumentErasureService)


def test_query_cache_selection():
    assert isinstance(build_query_cache_from_env(DSN, {}), InMemoryQueryCache)
    assert isinstance(
        build_query_cache_from_env(DSN, {"KB_QUERY_CACHE": "postgres"}),
        PostgresQueryCache,
    )
    with pytest.raises(ValueError):
        build_query_cache_from_env(DSN, {"KB_QUERY_CACHE": "unknown"})


def test_hybrid_retrieval_service_wires_configured_query_cache():
    config = RetrievalConfig(audience_allowlist=frozenset({"internal_only"}))
    base_env = {"KB_EMBEDDER": "hashing"}

    local = build_hybrid_retrieval_service_from_env(dsn=DSN, config=config, environ=base_env)
    assert isinstance(local, HybridRetrievalService)
    assert isinstance(local._retriever.cache, InMemoryQueryCache)

    shared = build_hybrid_retrieval_service_from_env(
        dsn=DSN, config=config, environ={**base_env, "KB_QUERY_CACHE": "postgres"}
    )
    assert isinstance(shared, HybridRetrievalService)
    assert isinstance(shared._retriever.cache, PostgresQueryCache)


class _StubReranker:
    model_version = "stub-reranker"

    async def rerank(self, query, candidates, *, limit):  # noqa: ANN001, ANN201
        return list(candidates)[:limit]


def test_hybrid_retrieval_service_enables_rerank_when_env_has_reranker(monkeypatch):
    stub = _StubReranker()
    monkeypatch.setattr("kb.assembly.build_reranker_from_env", lambda env: stub)
    config = RetrievalConfig(audience_allowlist=frozenset({"internal_only"}))

    service = build_hybrid_retrieval_service_from_env(
        dsn=DSN, config=config, environ={"KB_EMBEDDER": "hashing"}
    )

    assert service._retriever._reranker is stub
    assert service._retriever._config.rerank_enabled is True


def test_hybrid_retrieval_service_keeps_rerank_disabled_without_env():
    config = RetrievalConfig(audience_allowlist=frozenset({"internal_only"}))

    service = build_hybrid_retrieval_service_from_env(
        dsn=DSN, config=config, environ={"KB_EMBEDDER": "hashing"}
    )

    assert service._retriever._reranker is None
    assert service._retriever._config.rerank_enabled is False


def test_hybrid_retrieval_service_rejects_enabled_rerank_without_reranker():
    config = RetrievalConfig(audience_allowlist=frozenset({"internal_only"}), rerank_enabled=True)

    with pytest.raises(ValueError):
        build_hybrid_retrieval_service_from_env(
            dsn=DSN, config=config, environ={"KB_EMBEDDER": "hashing"}
        )
