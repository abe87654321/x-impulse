"""检索参数管理面设置 —— FR-04-11 权威文档标记 / FR-04-13 参数在线调优。

设置持久化在 `service_settings`（只存管理员显式覆盖的值）；检索每次请求读取并合并到
`RetrievalConfig` 基线上，因此修改后即时生效，无需重启。
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, cast

from kb.generation.params import GenerationParams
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
GENERATION_TEMPERATURE_KEY = "generation.temperature"
GENERATION_MAX_TOKENS_KEY = "generation.max_tokens"
STAGED_KEY = "retrieval.staged"
ALLOWED_SETTING_KEYS = (
    AUTHORITATIVE_DOCS_KEY,
    FUSION_KEY,
    BM25_WEIGHT_KEY,
    VECTOR_WEIGHT_KEY,
    TOP_K_KEY,
    MIN_SCORE_KEY,
    GLOSSARY_KEY,
    GENERATION_TEMPERATURE_KEY,
    GENERATION_MAX_TOKENS_KEY,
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
        if key in {GLOSSARY_KEY, GENERATION_TEMPERATURE_KEY, GENERATION_MAX_TOKENS_KEY}:
            continue
        if key == AUTHORITATIVE_DOCS_KEY:
            changes["authoritative_doc_ids"] = frozenset(
                cast(Sequence[str], _normalize_value(key, value))
            )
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
        return replace(base, **cast(dict[str, Any], changes))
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

    async def config_for(
        self,
        tenant_id: str,
        base: RetrievalConfig,
        *,
        cohort_key: str | None = None,
    ) -> RetrievalConfig:
        overrides = await self._merged_overrides(tenant_id, cohort_key)
        return apply_retrieval_overrides(base, overrides)

    async def glossary_for(
        self,
        tenant_id: str,
        default: Glossary | None = None,
        *,
        cohort_key: str | None = None,
    ) -> Glossary:
        overrides = await self._merged_overrides(tenant_id, cohort_key)
        raw = overrides.get(GLOSSARY_KEY)
        if raw is None:
            return default if default is not None else Glossary(entries=())
        try:
            return glossary_from_mapping(cast(Mapping[str, object], raw))
        except ValueError as exc:
            raise RetrievalSettingsError(str(exc)) from exc

    async def generation_params_for(
        self, tenant_id: str, *, cohort_key: str | None = None
    ) -> GenerationParams:
        overrides = await self._merged_overrides(tenant_id, cohort_key)
        temperature = overrides.get(GENERATION_TEMPERATURE_KEY, 0.0)
        max_tokens = overrides.get(GENERATION_MAX_TOKENS_KEY)
        if (
            isinstance(temperature, bool)
            or not isinstance(temperature, (int, float))
            or not 0.0 <= float(temperature) <= 2.0
        ):
            raise RetrievalSettingsError("generation.temperature 取值非法")
        if max_tokens is not None and (
            isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens <= 0
        ):
            raise RetrievalSettingsError("generation.max_tokens 取值非法")
        return GenerationParams(
            temperature=float(temperature),
            max_tokens=max_tokens,
        )

    async def staged_for(self, roles: Sequence[str], tenant_id: str) -> dict[str, object] | None:
        self._require(roles, self._readers, "读取检索设置")
        return await self._load_staged(tenant_id)

    async def update(
        self,
        roles: Sequence[str],
        tenant_id: str,
        updates: Mapping[str, object],
        *,
        updated_by: str,
        rollout_percent: int = 100,
    ) -> dict[str, object]:
        self._require(roles, self._writers, "修改检索设置")
        if (
            isinstance(rollout_percent, bool)
            or not isinstance(rollout_percent, int)
            or not 1 <= rollout_percent <= 100
        ):
            raise RetrievalSettingsError("rollout_percent 必须是 1..100 的整数")
        normalized = {key: _normalize_value(key, value) for key, value in updates.items()}
        existing = await self._load_overrides(tenant_id)
        if rollout_percent == 100:
            apply_retrieval_overrides(_validation_base(), {**existing, **normalized})
            for key, value in normalized.items():
                await self._store.put(tenant_id, key, value, updated_by)
            return {**existing, **normalized}
        staged = await self._load_staged(tenant_id)
        staged_values = staged["values"] if staged is not None else {}
        assert isinstance(staged_values, dict)
        merged_staged = {**staged_values, **normalized}
        apply_retrieval_overrides(_validation_base(), {**existing, **merged_staged})
        await self._store.put(
            tenant_id,
            STAGED_KEY,
            {"percent": rollout_percent, "values": merged_staged},
            updated_by,
        )
        return existing

    async def promote(
        self, roles: Sequence[str], tenant_id: str, *, updated_by: str
    ) -> dict[str, object]:
        self._require(roles, self._writers, "发布检索设置")
        staged = await self._load_staged(tenant_id)
        if staged is None:
            raise RetrievalSettingsError("没有待发布的灰度配置")
        existing = await self._load_overrides(tenant_id)
        values = staged["values"]
        assert isinstance(values, dict)
        for key, value in values.items():
            await self._store.put(tenant_id, key, value, updated_by)
        await self._store.delete(tenant_id, STAGED_KEY)
        return {**existing, **values}

    async def discard(self, roles: Sequence[str], tenant_id: str) -> None:
        self._require(roles, self._writers, "丢弃检索灰度配置")
        await self._store.delete(tenant_id, STAGED_KEY)

    async def _merged_overrides(self, tenant_id: str, cohort_key: str | None) -> dict[str, object]:
        active = await self._load_overrides(tenant_id)
        staged = await self._load_staged(tenant_id)
        if staged is None:
            return active
        percent = staged["percent"]
        assert isinstance(percent, int)
        if _in_rollout(tenant_id, cohort_key, percent):
            values = staged["values"]
            assert isinstance(values, dict)
            return {**active, **values}
        return active

    async def _load_overrides(self, tenant_id: str) -> dict[str, object]:
        stored = await self._store.load(tenant_id)
        return {key: stored[key] for key in ALLOWED_SETTING_KEYS if key in stored}

    async def _load_staged(self, tenant_id: str) -> dict[str, object] | None:
        stored = await self._store.load(tenant_id)
        raw = stored.get(STAGED_KEY)
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise RetrievalSettingsError("灰度配置格式非法")
        percent = raw.get("percent")
        values = raw.get("values")
        if (
            isinstance(percent, bool)
            or not isinstance(percent, int)
            or not 1 <= percent <= 99
            or not isinstance(values, dict)
        ):
            raise RetrievalSettingsError("灰度配置格式非法")
        return {"percent": percent, "values": values}

    @staticmethod
    def _require(roles: Sequence[str], allowed: frozenset[str], action: str) -> None:
        if not any(role in allowed for role in roles):
            raise SettingsWriteDenied(f"当前角色无权{action}")


def _in_rollout(tenant_id: str, cohort_key: str | None, percent: int) -> bool:
    """灰度分桶：按 (tenant, cohort_key) 稳定哈希到 0..99，< percent 命中。"""
    if cohort_key is None:
        return False
    digest = hashlib.sha256(f"{tenant_id}\x00{cohort_key}".encode()).digest()
    bucket = int.from_bytes(digest[:4], "big") % 100
    return bucket < percent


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
    if key == GENERATION_TEMPERATURE_KEY:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RetrievalSettingsError("generation.temperature 必须是数值")
        temperature = float(value)
        if not 0.0 <= temperature <= 2.0:
            raise RetrievalSettingsError("generation.temperature 必须在 0..2 之间")
        return temperature
    if key == GENERATION_MAX_TOKENS_KEY:
        if isinstance(value, bool) or not isinstance(value, int):
            raise RetrievalSettingsError("generation.max_tokens 必须是正整数")
        if value <= 0:
            raise RetrievalSettingsError("generation.max_tokens 必须 > 0")
        return value
    raise RetrievalSettingsError(f"未知检索设置：{key}")


def _validation_base() -> RetrievalConfig:
    return RetrievalConfig(audience_allowlist=frozenset({"internal_only"}))


__all__ = [
    "ALLOWED_SETTING_KEYS",
    "AUTHORITATIVE_DOCS_KEY",
    "BM25_WEIGHT_KEY",
    "FUSION_KEY",
    "GENERATION_MAX_TOKENS_KEY",
    "GENERATION_TEMPERATURE_KEY",
    "GLOSSARY_KEY",
    "MIN_SCORE_KEY",
    "STAGED_KEY",
    "TOP_K_KEY",
    "VECTOR_WEIGHT_KEY",
    "RetrievalSettingsError",
    "RetrievalSettingsService",
    "apply_retrieval_overrides",
]
