"""检索与重排 —— 召回阶段过滤、融合、缓存与二次校验。"""

from kb.retrieval.cache import (
    InMemoryQueryCache,
    PostgresQueryCache,
    QueryCache,
    build_query_cache_from_env,
    make_cache_key,
)
from kb.retrieval.diagnostics import (
    RetrievalTrace,
    RetrievalTraced,
    ScoredHit,
    diagnose_retrieval,
)
from kb.retrieval.evaluation import (
    EvaluationCase,
    RerankDecision,
    RetrievalBaseline,
    decide_rerank,
    evaluate_baseline,
    load_eval_cases,
)
from kb.retrieval.fusion import fuse, rrf_fuse, weighted_fuse
from kb.retrieval.models import (
    ChunkRecord,
    HybridRecall,
    MetadataFilter,
    RecallFilter,
    RetrievalConfig,
    RetrievedChunk,
    ScoredChunk,
)
from kb.retrieval.pg_adapters import (
    HybridRecallBackend,
    HybridRetrievalService,
    PgChunkRepository,
    TenantAclRepository,
    load_audience_allowlist,
)
from kb.retrieval.query_expansion import (
    Glossary,
    QueryExpansion,
    build_glossary_from_env,
    expand_query,
    parse_glossary_json,
)
from kb.retrieval.query_rewrite import (
    MAX_HISTORY_TURNS,
    QueryRewrite,
    rewrite_query,
)
from kb.retrieval.query_understanding import (
    IntentClass,
    QueryUnderstanding,
    ResolvedTime,
    split_question,
    understand_query,
)
from kb.retrieval.rerank import (
    CrossEncoderReranker,
    RerankConfigError,
    Reranker,
    build_reranker_from_env,
)
from kb.retrieval.retriever import (
    AclPermissionChecker,
    AclRepository,
    ChunkRepository,
    PermissionChecker,
    RecallBackend,
    Retriever,
)

__all__ = [
    "AclPermissionChecker",
    "AclRepository",
    "CrossEncoderReranker",
    "EvaluationCase",
    "Glossary",
    "QueryExpansion",
    "ChunkRecord",
    "build_glossary_from_env",
    "expand_query",
    "parse_glossary_json",
    "ChunkRepository",
    "HybridRecall",
    "HybridRecallBackend",
    "HybridRetrievalService",
    "InMemoryQueryCache",
    "IntentClass",
    "MAX_HISTORY_TURNS",
    "PostgresQueryCache",
    "QueryRewrite",
    "QueryUnderstanding",
    "ResolvedTime",
    "rewrite_query",
    "split_question",
    "understand_query",
    "MetadataFilter",
    "PgChunkRepository",
    "PermissionChecker",
    "QueryCache",
    "build_query_cache_from_env",
    "RerankConfigError",
    "RerankDecision",
    "Reranker",
    "RetrievalTrace",
    "RetrievalTraced",
    "ScoredHit",
    "diagnose_retrieval",
    "RecallBackend",
    "RecallFilter",
    "RetrievalBaseline",
    "RetrievalConfig",
    "RetrievedChunk",
    "Retriever",
    "ScoredChunk",
    "TenantAclRepository",
    "build_reranker_from_env",
    "decide_rerank",
    "evaluate_baseline",
    "fuse",
    "load_audience_allowlist",
    "load_eval_cases",
    "make_cache_key",
    "rrf_fuse",
    "weighted_fuse",
]
