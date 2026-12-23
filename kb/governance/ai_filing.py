"""生成式 AI 备案适用性判定辅助与备案材料输出 —— FR-14-01 / FR-14-02。

依据《生成式人工智能服务管理暂行办法》两个条件做提示性判定：
① 向境内公众提供生成式 AI 服务；② 具有舆论属性或社会动员能力。
产品只输出辅助判断与材料草稿，不替代客户/法务结论。
配置存 `service_settings`（`compliance.ai_filing_profile`）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.audit.writer import AuditEvent, AuditStore
from kb.database import dsn_from_env
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_READERS,
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

FILING_PROFILE_KEY = "compliance.ai_filing_profile"
_DEPLOYMENT_FORMS = frozenset(
    {"internal_enterprise", "customer_service_embedded", "public_service"}
)
_DEFAULT_SECURITY_MEASURES = (
    "内容安全过滤与敏感词策略（FR-14-03）",
    "禁答话题与拦截审计（FR-14-04/08）",
    "生成式 AI 标识（FR-14-06）",
    "审计日志哈希链（FR-09）",
    "分层限流与批量抽取检测（FR-16）",
    "知识源授权依据登记（FR-14-05）",
)
_PROFILE_FIELDS = frozenset(
    {
        "deployment_form",
        "public_facing",
        "public_opinion_attributes",
        "model_names",
        "corpus_statement",
        "security_measures",
    }
)


class AiFilingError(ValueError):
    """备案辅助配置非法。"""


@dataclass(frozen=True)
class FilingProfile:
    deployment_form: str = "internal_enterprise"
    public_facing: bool = False
    public_opinion_attributes: bool = False
    model_names: tuple[str, ...] = ()
    corpus_statement: str = ""
    security_measures: tuple[str, ...] = _DEFAULT_SECURITY_MEASURES

    def to_dict(self) -> dict[str, object]:
        return {
            "deployment_form": self.deployment_form,
            "public_facing": self.public_facing,
            "public_opinion_attributes": self.public_opinion_attributes,
            "model_names": list(self.model_names),
            "corpus_statement": self.corpus_statement,
            "security_measures": list(self.security_measures),
        }


@dataclass(frozen=True)
class FilingAssessment:
    applicability: str
    reasons: tuple[str, ...]
    checklist: tuple[str, ...]
    disclaimer: str = (
        "本判定仅为产品辅助提示，不构成法律意见；是否触发备案义务请由客户法务确认。"
    )

    def to_dict(self) -> dict[str, object]:
        return {
            "applicability": self.applicability,
            "reasons": list(self.reasons),
            "checklist": list(self.checklist),
            "disclaimer": self.disclaimer,
        }


@dataclass(frozen=True)
class FilingSourceRecord:
    source_id: str
    display_name: str
    authorization_basis: str | None
    usage_scope: str | None
    audience: str
    status: str

    def to_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "display_name": self.display_name,
            "authorization_basis": self.authorization_basis,
            "usage_scope": self.usage_scope,
            "audience": self.audience,
            "status": self.status,
        }


@dataclass(frozen=True)
class FilingMaterials:
    models: tuple[str, ...]
    corpus_statement: str
    sources: tuple[FilingSourceRecord, ...]
    security_measures: tuple[str, ...]
    generated_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "models": list(self.models),
            "corpus_statement": self.corpus_statement,
            "sources": [item.to_dict() for item in self.sources],
            "security_measures": list(self.security_measures),
            "generated_at": self.generated_at.isoformat(),
        }


class FilingSourceRepository(Protocol):
    async def list_sources(self, tenant_id: str) -> tuple[FilingSourceRecord, ...]: ...


class InMemoryFilingSourceRepository:
    def __init__(self) -> None:
        self._sources: dict[str, list[FilingSourceRecord]] = {}

    def add(self, record: FilingSourceRecord, *, tenant_id: str = "t1") -> None:
        self._sources.setdefault(tenant_id, []).append(record)

    async def list_sources(self, tenant_id: str) -> tuple[FilingSourceRecord, ...]:
        return tuple(self._sources.get(tenant_id, ()))


_SOURCES_SQL = """
SELECT source_id, display_name, authorization_basis, usage_scope, audience, status
FROM sources WHERE tenant_id = $1 ORDER BY source_id
"""


class PostgresFilingSourceRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def list_sources(self, tenant_id: str) -> tuple[FilingSourceRecord, ...]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_SOURCES_SQL, tenant_id)
        finally:
            await conn.close()
        return tuple(
            FilingSourceRecord(
                source_id=str(row["source_id"]),
                display_name=str(row["display_name"]),
                authorization_basis=(
                    None
                    if row["authorization_basis"] is None
                    else str(row["authorization_basis"])
                ),
                usage_scope=(
                    None if row["usage_scope"] is None else str(row["usage_scope"])
                ),
                audience=str(row["audience"]),
                status=str(row["status"]),
            )
            for row in rows
        )


class AiFilingService:
    def __init__(
        self,
        store: SettingsStore,
        sources: FilingSourceRepository,
        *,
        audit: AuditStore | None = None,
        writers: frozenset[str] = DEFAULT_SETTINGS_WRITERS,
        readers: frozenset[str] = DEFAULT_SETTINGS_READERS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._sources = sources
        self._audit = audit
        self._writers = writers
        self._readers = readers
        self._clock = clock or (lambda: datetime.now(UTC))

    async def profile_for(self, tenant_id: str) -> FilingProfile:
        stored = await self._store.load(tenant_id)
        raw = stored.get(FILING_PROFILE_KEY)
        if raw is None:
            return FilingProfile()
        if not isinstance(raw, Mapping):
            raise AiFilingError("备案配置必须是对象")
        return _parse_profile(raw)

    async def update_profile(
        self,
        roles: Sequence[str],
        tenant_id: str,
        updates: Mapping[str, object],
        *,
        updated_by: str,
    ) -> FilingProfile:
        self._require(roles, self._writers, "修改备案配置")
        if not isinstance(updates, Mapping) or not updates:
            raise AiFilingError("没有需要修改的字段")
        unknown = set(updates) - _PROFILE_FIELDS
        if unknown:
            raise AiFilingError(f"未知字段：{sorted(unknown)}")
        current = (await self.profile_for(tenant_id)).to_dict()
        merged = dict(current)
        merged.update(dict(updates))
        profile = _parse_profile(merged)
        await self._store.put(
            tenant_id, FILING_PROFILE_KEY, profile.to_dict(), updated_by
        )
        if self._audit is not None:
            await self._audit.append(
                AuditEvent(
                    category="admin",
                    action="filing_profile_updated",
                    tenant_id=tenant_id,
                    principal_id=updated_by,
                    actor_id=updated_by,
                    target_type="settings",
                    target_id=FILING_PROFILE_KEY,
                    payload={"fields": sorted(updates)},
                ),
                now=self._clock(),
            )
        return profile

    async def assess(self, tenant_id: str) -> FilingAssessment:
        profile = await self.profile_for(tenant_id)
        reasons: list[str] = []
        if not profile.public_facing:
            reasons.append("未向境内公众提供生成式 AI 服务，通常不触发备案条件之一")
        if not profile.public_opinion_attributes:
            reasons.append("未体现舆论属性或社会动员能力，通常不触发备案条件之二")
        if not profile.public_facing or not profile.public_opinion_attributes:
            return FilingAssessment(
                applicability="likely_not_applicable",
                reasons=tuple(reasons),
                checklist=(
                    "若后续面向公众或嵌入对外客服，请重新评估",
                    "保留内部使用范围与权限控制记录",
                ),
            )
        return FilingAssessment(
            applicability="likely_applicable",
            reasons=(
                "向境内公众提供生成式 AI 服务",
                "具备舆论属性或社会动员能力（按客户实际判定）",
            ),
            checklist=(
                "安全评估与算法备案材料准备",
                "语料来源与授权依据清单核对",
                "内容安全过滤、标识与人工干预机制核验",
            ),
        )

    async def materials_for(
        self, roles: Sequence[str], tenant_id: str
    ) -> FilingMaterials:
        self._require(roles, self._readers, "生成备案材料")
        profile = await self.profile_for(tenant_id)
        sources = await self._sources.list_sources(tenant_id)
        return FilingMaterials(
            models=profile.model_names,
            corpus_statement=profile.corpus_statement,
            sources=sources,
            security_measures=profile.security_measures,
            generated_at=self._clock(),
        )

    async def report_for(
        self, roles: Sequence[str], tenant_id: str
    ) -> dict[str, object]:
        self._require(roles, self._readers, "读取备案信息")
        profile = await self.profile_for(tenant_id)
        assessment = await self.assess(tenant_id)
        materials = await self.materials_for(roles, tenant_id)
        return {
            "profile": profile.to_dict(),
            "assessment": assessment.to_dict(),
            "materials": materials.to_dict(),
        }

    @staticmethod
    def _require(roles: Sequence[str], allowed: frozenset[str], action: str) -> None:
        if not any(role in allowed for role in roles):
            raise SettingsWriteDenied(f"当前角色无权{action}")


def _parse_profile(raw: Mapping[str, object]) -> FilingProfile:
    deployment_form = raw.get("deployment_form", "internal_enterprise")
    if not isinstance(deployment_form, str) or deployment_form not in _DEPLOYMENT_FORMS:
        raise AiFilingError("deployment_form 非法")
    public_facing = raw.get("public_facing", False)
    public_opinion = raw.get("public_opinion_attributes", False)
    if not isinstance(public_facing, bool) or not isinstance(public_opinion, bool):
        raise AiFilingError("public_facing / public_opinion_attributes 必须是布尔值")
    model_names = raw.get("model_names", ())
    if not isinstance(model_names, (list, tuple)) or not all(
        isinstance(item, str) and item.strip() for item in model_names
    ):
        raise AiFilingError("model_names 必须是字符串列表")
    corpus_statement = raw.get("corpus_statement", "")
    if not isinstance(corpus_statement, str):
        raise AiFilingError("corpus_statement 必须是字符串")
    measures_raw = raw.get("security_measures", _DEFAULT_SECURITY_MEASURES)
    if not isinstance(measures_raw, (list, tuple)) or not all(
        isinstance(item, str) and item.strip() for item in measures_raw
    ):
        raise AiFilingError("security_measures 必须是字符串列表")
    return FilingProfile(
        deployment_form=deployment_form,
        public_facing=public_facing,
        public_opinion_attributes=public_opinion,
        model_names=tuple(item.strip() for item in model_names),
        corpus_statement=corpus_statement.strip(),
        security_measures=tuple(item.strip() for item in measures_raw),
    )


__all__ = [
    "FILING_PROFILE_KEY",
    "AiFilingError",
    "AiFilingService",
    "FilingAssessment",
    "FilingMaterials",
    "FilingProfile",
    "FilingSourceRecord",
    "FilingSourceRepository",
    "InMemoryFilingSourceRepository",
    "PostgresFilingSourceRepository",
]
