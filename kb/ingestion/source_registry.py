"""知识源管理 —— FR-08-01。

管理面知识源（连接器）的增删改查：同步策略、范围规则、受众与信任级别配置。
受众默认 `internal_only`（I-8），放宽必须显式传 `audience="customer_safe"`。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

import asyncpg

from kb.database import dsn_from_env

SOURCE_TYPES = frozenset(
    {"confluence", "sharepoint", "notion", "smb", "s3", "rdbms", "ticket", "upload"}
)
SYNC_POLICIES = frozenset({"realtime", "scheduled", "manual"})
AUDIENCES = frozenset({"internal_only", "customer_safe"})
TRUST_TIERS = frozenset({"authoritative", "curated", "internal", "user_generated", "external"})
SOURCE_STATUSES = frozenset({"active", "paused", "error", "disabled"})


class SourceAdminError(ValueError):
    """知识源配置非法。"""


class SourceNotFoundError(SourceAdminError):
    """知识源不存在。"""


class SourceAlreadyExistsError(SourceAdminError):
    """知识源 ID 已存在。"""


class SourceInUseError(SourceAdminError):
    """知识源下仍有文档，不能直接删除（外键 RESTRICT）。"""


@dataclass(frozen=True)
class SourceRecord:
    source_id: str
    tenant_id: str
    source_type: str
    display_name: str
    config: dict[str, object]
    capabilities: dict[str, object]
    sync_policy: str
    sync_interval_sec: int | None
    scope_rules: dict[str, object]
    trust_tier: str
    audience: str
    status: str
    authorization_basis: str | None = None
    usage_scope: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "tenant_id": self.tenant_id,
            "source_type": self.source_type,
            "display_name": self.display_name,
            "config": self.config,
            "capabilities": self.capabilities,
            "sync_policy": self.sync_policy,
            "sync_interval_sec": self.sync_interval_sec,
            "scope_rules": self.scope_rules,
            "trust_tier": self.trust_tier,
            "audience": self.audience,
            "status": self.status,
            "authorization_basis": self.authorization_basis,
            "usage_scope": self.usage_scope,
        }


_LIST_SQL = """
SELECT source_id, tenant_id, source_type, display_name, config, capabilities,
       sync_policy, sync_interval_sec, scope_rules, trust_tier, audience, status,
       authorization_basis, usage_scope
FROM sources WHERE tenant_id = $1 ORDER BY source_id
"""
_GET_SQL = """
SELECT source_id, tenant_id, source_type, display_name, config, capabilities,
       sync_policy, sync_interval_sec, scope_rules, trust_tier, audience, status,
       authorization_basis, usage_scope
FROM sources WHERE tenant_id = $1 AND source_id = $2
"""
_INSERT_SQL = """
INSERT INTO sources
    (source_id, tenant_id, source_type, display_name, config, capabilities,
     sync_policy, sync_interval_sec, scope_rules, trust_tier, audience, status,
     authorization_basis, usage_scope)
VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, $7, $8, $9::jsonb, $10, $11, 'active', $12, $13)
RETURNING source_id, tenant_id, source_type, display_name, config, capabilities,
          sync_policy, sync_interval_sec, scope_rules, trust_tier, audience, status,
          authorization_basis, usage_scope
"""
_UPDATE_SQL = """
UPDATE sources
SET display_name = $3, config = $4::jsonb, sync_policy = $5,
    sync_interval_sec = $6, scope_rules = $7::jsonb, trust_tier = $8,
    audience = $9, status = $10, authorization_basis = $11, usage_scope = $12,
    updated_at = now()
WHERE tenant_id = $1 AND source_id = $2
RETURNING source_id, tenant_id, source_type, display_name, config, capabilities,
          sync_policy, sync_interval_sec, scope_rules, trust_tier, audience, status,
          authorization_basis, usage_scope
"""
_DELETE_SQL = "DELETE FROM sources WHERE tenant_id = $1 AND source_id = $2"


def _validate_fields(
    *,
    source_type: str,
    display_name: str,
    sync_policy: str,
    sync_interval_sec: int | None,
    audience: str,
    trust_tier: str,
    status: str,
) -> None:
    if source_type not in SOURCE_TYPES:
        raise SourceAdminError(f"未知知识源类型：{source_type}")
    if not display_name.strip():
        raise SourceAdminError("display_name 不能为空")
    if sync_policy not in SYNC_POLICIES:
        raise SourceAdminError(f"未知同步策略：{sync_policy}")
    if sync_interval_sec is not None and (
        isinstance(sync_interval_sec, bool)
        or not isinstance(sync_interval_sec, int)
        or sync_interval_sec <= 0
    ):
        raise SourceAdminError("sync_interval_sec 必须是正整数")
    if audience not in AUDIENCES:
        raise SourceAdminError(f"未知受众：{audience}")
    if trust_tier not in TRUST_TIERS:
        raise SourceAdminError(f"未知信任级别：{trust_tier}")
    if status not in SOURCE_STATUSES:
        raise SourceAdminError(f"未知状态：{status}")


class PostgresSourceRegistry:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def create(
        self,
        tenant_id: str,
        *,
        source_id: str,
        source_type: str,
        display_name: str,
        config: Mapping[str, object] | None = None,
        sync_policy: str = "scheduled",
        sync_interval_sec: int | None = None,
        scope_rules: Mapping[str, object] | None = None,
        audience: str = "internal_only",
        trust_tier: str = "internal",
        authorization_basis: str | None = None,
        usage_scope: str | None = None,
    ) -> SourceRecord:
        if not isinstance(source_id, str) or not source_id.strip():
            raise SourceAdminError("source_id 不能为空")
        clean_basis = _clean_optional(authorization_basis, "authorization_basis")
        clean_scope = _clean_optional(usage_scope, "usage_scope")
        _validate_fields(
            source_type=source_type,
            display_name=display_name,
            sync_policy=sync_policy,
            sync_interval_sec=sync_interval_sec,
            audience=audience,
            trust_tier=trust_tier,
            status="active",
        )
        conn = await asyncpg.connect(self._dsn)
        try:
            try:
                row = await conn.fetchrow(
                    _INSERT_SQL,
                    source_id,
                    tenant_id,
                    source_type,
                    display_name,
                    json.dumps(dict(config or {}), ensure_ascii=False),
                    "{}",
                    sync_policy,
                    sync_interval_sec,
                    json.dumps(dict(scope_rules or {}), ensure_ascii=False),
                    trust_tier,
                    audience,
                    clean_basis,
                    clean_scope,
                )
            except asyncpg.UniqueViolationError as exc:
                raise SourceAlreadyExistsError(source_id) from exc
        finally:
            await conn.close()
        return _to_record(row)

    async def list(self, tenant_id: str) -> list[SourceRecord]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_SQL, tenant_id)
        finally:
            await conn.close()
        return [_to_record(row) for row in rows]

    async def get(self, tenant_id: str, source_id: str) -> SourceRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SQL, tenant_id, source_id)
        finally:
            await conn.close()
        return None if row is None else _to_record(row)

    async def update(
        self,
        tenant_id: str,
        source_id: str,
        *,
        display_name: str | None = None,
        config: Mapping[str, object] | None = None,
        sync_policy: str | None = None,
        sync_interval_sec: int | None = None,
        scope_rules: Mapping[str, object] | None = None,
        audience: str | None = None,
        trust_tier: str | None = None,
        status: str | None = None,
        authorization_basis: str | None = None,
        usage_scope: str | None = None,
    ) -> SourceRecord:
        existing = await self.get(tenant_id, source_id)
        if existing is None:
            raise SourceNotFoundError(source_id)
        merged = {
            "display_name": display_name if display_name is not None else existing.display_name,
            "sync_policy": sync_policy if sync_policy is not None else existing.sync_policy,
            "sync_interval_sec": (
                sync_interval_sec if sync_interval_sec is not None else existing.sync_interval_sec
            ),
            "audience": audience if audience is not None else existing.audience,
            "trust_tier": trust_tier if trust_tier is not None else existing.trust_tier,
            "status": status if status is not None else existing.status,
            "authorization_basis": (
                authorization_basis
                if authorization_basis is not None
                else existing.authorization_basis
            ),
            "usage_scope": usage_scope if usage_scope is not None else existing.usage_scope,
        }
        _validate_fields(
            source_type=existing.source_type,
            display_name=str(merged["display_name"]),
            sync_policy=str(merged["sync_policy"]),
            sync_interval_sec=merged["sync_interval_sec"],  # type: ignore[arg-type]
            audience=str(merged["audience"]),
            trust_tier=str(merged["trust_tier"]),
            status=str(merged["status"]),
        )
        merged["authorization_basis"] = _clean_optional(
            merged["authorization_basis"], "authorization_basis"
        )
        merged["usage_scope"] = _clean_optional(merged["usage_scope"], "usage_scope")
        merged_config = config if config is not None else existing.config
        merged_scope = scope_rules if scope_rules is not None else existing.scope_rules
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _UPDATE_SQL,
                tenant_id,
                source_id,
                merged["display_name"],
                json.dumps(dict(merged_config), ensure_ascii=False),
                merged["sync_policy"],
                merged["sync_interval_sec"],
                json.dumps(dict(merged_scope), ensure_ascii=False),
                merged["trust_tier"],
                merged["audience"],
                merged["status"],
                merged["authorization_basis"],
                merged["usage_scope"],
            )
        finally:
            await conn.close()
        if row is None:
            raise SourceNotFoundError(source_id)
        return _to_record(row)

    async def delete(self, tenant_id: str, source_id: str) -> None:
        conn = await asyncpg.connect(self._dsn)
        try:
            try:
                result = await conn.execute(_DELETE_SQL, tenant_id, source_id)
            except asyncpg.ForeignKeyViolationError as exc:
                raise SourceInUseError(source_id) from exc
        finally:
            await conn.close()
        if result.endswith(" 0"):
            raise SourceNotFoundError(source_id)


def _to_record(row: asyncpg.Record) -> SourceRecord:
    return SourceRecord(
        source_id=str(row["source_id"]),
        tenant_id=str(row["tenant_id"]),
        source_type=str(row["source_type"]),
        display_name=str(row["display_name"]),
        config=_decode_json(row["config"]),
        capabilities=_decode_json(row["capabilities"]),
        sync_policy=str(row["sync_policy"]),
        sync_interval_sec=(
            None if row["sync_interval_sec"] is None else int(row["sync_interval_sec"])
        ),
        scope_rules=_decode_json(row["scope_rules"]),
        trust_tier=str(row["trust_tier"]),
        audience=str(row["audience"]),
        status=str(row["status"]),
        authorization_basis=(
            None if row["authorization_basis"] is None else str(row["authorization_basis"])
        ),
        usage_scope=None if row["usage_scope"] is None else str(row["usage_scope"]),
    )


def _clean_optional(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SourceAdminError(f"{name} 必须是字符串或 null")
    cleaned = value.strip()
    if not cleaned:
        raise SourceAdminError(f"{name} 不能为空字符串")
    return cleaned


def _decode_json(value: object) -> dict[str, object]:
    if isinstance(value, str):
        loaded = json.loads(value)
        return dict(loaded) if isinstance(loaded, dict) else {}
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    return {}


__all__ = [
    "AUDIENCES",
    "SOURCE_STATUSES",
    "SOURCE_TYPES",
    "SYNC_POLICIES",
    "TRUST_TIERS",
    "PostgresSourceRegistry",
    "SourceAdminError",
    "SourceAlreadyExistsError",
    "SourceInUseError",
    "SourceNotFoundError",
    "SourceRecord",
]
