"""知识来源授权依据校验 —— FR-14-05。

知识源必须在 `sources.authorization_basis` 登记授权依据（可选 `usage_scope`
说明使用范围）才允许进入生产索引；未登记时索引流水线拒绝执行。
"""

from __future__ import annotations

from typing import Protocol

import asyncpg

from kb.database import dsn_from_env


class SourceUnauthorizedError(RuntimeError):
    """知识源未登记授权依据，禁止进入索引。"""


class SourceAuthorizationChecker(Protocol):
    async def is_authorized(self, tenant_id: str, source_id: str) -> bool: ...


_AUTH_SQL = """
SELECT authorization_basis FROM sources WHERE tenant_id = $1 AND source_id = $2
"""


class PostgresSourceAuthorizationChecker:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def is_authorized(self, tenant_id: str, source_id: str) -> bool:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_AUTH_SQL, tenant_id, source_id)
        finally:
            await conn.close()
        if row is None:
            return False
        basis = row["authorization_basis"]
        return isinstance(basis, str) and bool(basis.strip())


__all__ = [
    "PostgresSourceAuthorizationChecker",
    "SourceAuthorizationChecker",
    "SourceUnauthorizedError",
]
