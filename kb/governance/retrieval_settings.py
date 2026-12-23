"""检索参数管理面设置 —— FR-04-11 权威文档标记 / FR-04-13 参数在线调优。

设置持久化在 `service_settings`（只存管理员显式覆盖的值）；检索每次请求读取并合并到
`RetrievalConfig` 基线上，因此修改后即时生效，无需重启。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore
from kb.retrieval.models import RetrievalConfig
from kb.retrieval.query_expansion import Glossary, glossary_from_mapping

AUTHORITATIVE_DOCS_KEY = "retrieval.authoritative_doc_ids"
FUSION_KEY = "retrieval.fusion"
BM25_WEIGHT_KEY = "retrieval.bm25_weight"
VECTOR_WEIGHT_KEY = "retrieval.vector_weight"
TOP_K_KEY = "retrieval.top_k"
MIN_SCORE_KEY = "retrieval.min_score"
GLOSSARY_KEY = "retrieval.term_glossary"
ALLOWED_SETTING_KEYS = (
    AUTHORITATIVE_DOCS_KEY,
    FUSION_KEY,
    BM25_WEIGHT_KEY,
    VECTOR_WEIGHT_KEY,
    TOP_K_KEY,
    MIN_SCORE_KEY,
    GLOSSARY_KEY,
)
_FUSION_VALUES = frozenset({"weighted", "rrf"})


class RetrievalSettingsError(ValueError):
    """检索设置键未知或取值非法。"""


def apply_retrieval_overrides(
    base: RetrievalConfig, overrides: Mapping[str, object]
) -> RetrievalConfig:
    """把管理面覆盖值合并到基线配置；未知键或非法值抛 `RetrievalSettingsError`。"""
    if not overrides:
        return base
    changes: dict[str, object] = {}
    for key, value in overrides.items():
        if key == GLOSSARY_KEY:
            continue
        if key == AUTHORITATIVE_DOCS_KEY:
            changes["authoritative_doc_ids"] = frozenset(_normalize_value(key, value))
        elif key == FUSION_KEY:
            changes["fusion"] = _normalize_value(key, value)
        elif key == BM25_WEIGHT_KEY:
            changes["bm25_weight"] = _normalize_value(key, value)
        elif key == VECTOR_WEIGHT_KEY:
            changes["vector_weight"] = _normalize_value(key, value)
        elif key == TOP_K_KEY:
            changes["top_k"] = _normalize_value(key, value)
        elif key == MIN_SCORE_KEY:
            changes["min_score"] = _normalize_value(key, value)
        else:
            raise RetrievalSettingsError(f"未知检索设置：{key}")
    try:
        return replace(base, **changes)
    except ValueError as exc:
        raise RetrievalSettingsError(str(exc)) from exc


class RetrievalSettingsService:
    def __init__(
        self,
        store: SettingsStore,
        *,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
    ) -> None:
        self._store = store
        self._writers = writers
        self._readers = readers

    async def overrides_for(self, roles: Sequence[str], tenant_id: str) -> dict[str, object]:
        self._require(roles, self._readers, "读取检索设置")
        return await self._load_overrides(tenant_id)

    async def config_for(self, tenant_id: str, base: RetrievalConfig) -> RetrievalConfig:
        return apply_retrieval_overrides(base, await self._load_overrides(tenant_id))

    async def glossary_for(self, tenant_id: str, default: Glossary | None = None) -> Glossary:
        overrides = await self._load_overrides(tenant_id)
        raw = overrides.get(GLOSSARY_KEY)
        if raw is None:
            return default if default is not None else Glossary(entries=())
        try:
            return glossary_from_mapping(raw)
        except ValueError as exc:
            raise RetrievalSettingsError(str(exc)) from exc

    async def update(
        self,
        roles: Sequence[str],
        tenant_id: str,
        updates: Mapping[str, object],
        *,
        updated_by: str,
    ) -> dict[str, object]:
        self._require(roles, self._writers, "修改检索设置")
        normalized = {key: _normalize_value(key, value) for key, value in updates.items()}
        existing = await self._load_overrides(tenant_id)
        apply_retrieval_overrides(_validation_base(), {**existing, **normalized})
        for key, value in normalized.items():
            await self._store.put(tenant_id, key, value, updated_by)
        return {**existing, **normalized}

    async def _load_overrides(self, tenant_id: str) -> dict[str, object]:
        stored = await self._store.load(tenant_id)
        return {key: stored[key] for key in ALLOWED_SETTING_KEYS if key in stored}

    @staticmethod
    def _require(roles: Sequence[str], allowed: frozenset[str], action: str) -> None:
        if not any(role in allowed for role in roles):
            raise SettingsWriteDenied(f"当前角色无权{action}")


def _normalize_value(key: str, value: object) -> object:
    if key == AUTHORITATIVE_DOCS_KEY:
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            raise RetrievalSettingsError("authoritative_doc_ids 必须是非空字符串列表")
        return sorted({item.strip() for item in value})
    if key == FUSION_KEY:
        if not isinstance(value, str) or value not in _FUSION_VALUES:
            raise RetrievalSettingsError(f"fusion 必须是 {sorted(_FUSION_VALUES)} 之一")
        return value
    if key in {BM25_WEIGHT_KEY, VECTOR_WEIGHT_KEY, MIN_SCORE_KEY}:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RetrievalSettingsError(f"{key} 必须是数值")
        number = float(value)
        if number < 0:
            raise RetrievalSettingsError(f"{key} 不得为负")
        return number
    if key == TOP_K_KEY:
        if isinstance(value, bool) or not isinstance(value, int):
            raise RetrievalSettingsError("top_k 必须是正整数")
        if value <= 0:
            raise RetrievalSettingsError("top_k 必须 > 0")
        return value
    if key == GLOSSARY_KEY:
        if not isinstance(value, dict):
            raise RetrievalSettingsError("term_glossary 必须是对象")
        try:
            glossary = glossary_from_mapping(value)
        except ValueError as exc:
            raise RetrievalSettingsError(str(exc)) from exc
        return {term: list(synonyms) for term, synonyms in glossary.entries}
    raise RetrievalSettingsError(f"未知检索设置：{key}")


def _validation_base() -> RetrievalConfig:
    return RetrievalConfig(audience_allowlist=frozenset({"internal_only"}))


__all__ = [
    "ALLOWED_SETTING_KEYS",
    "AUTHORITATIVE_DOCS_KEY",
    "BM25_WEIGHT_KEY",
    "FUSION_KEY",
    "GLOSSARY_KEY",
    "MIN_SCORE_KEY",
    "TOP_K_KEY",
    "VECTOR_WEIGHT_KEY",
    "RetrievalSettingsError",
    "RetrievalSettingsService",
    "apply_retrieval_overrides",
]
