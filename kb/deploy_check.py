"""部署前自检工具 —— 配置/迁移/运行前提检查。

用法：
    DATABASE_URL=postgresql://kb:dev@localhost:5433/kb python -m kb.deploy_check
退出码 0 表示无阻断问题；1 表示存在问题。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Mapping

import asyncpg

from kb.database import dsn_from_env

EXPECTED_TABLE_COUNT = 36
REQUIRED_TABLES = (
    "tenants",
    "deployment_profiles",
    "sources",
    "documents",
    "chunks",
    "queries",
    "answers",
    "citations",
    "audit_log",
    "feedback",
    "service_settings",
    "query_cache",
    "eval_sets",
    "eval_cases",
    "eval_runs",
    "curated_qa",
    "erasure_requests",
    "erasure_scopes",
    "suppression_list",
    "answer_takedowns",
    "query_traces",
    "online_review_samples",
    "user_favorites",
)
_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"", "0", "false", "no", "off"}


def check_env(environ: Mapping[str, str] | None = None) -> dict[str, object]:
    env = os.environ if environ is None else environ
    issues: list[str] = []
    warnings: list[str] = []

    retain_raw = env.get("KB_RETAIN_RAW_QUESTIONS", "").strip().lower()
    if retain_raw not in _TRUTHY | _FALSY:
        issues.append("KB_RETAIN_RAW_QUESTIONS 取值非法（应为 true/false）")

    kek = env.get("KB_KEK_BASE64", "").strip()
    if bool(kek) != bool(env.get("KB_AUDIT_PII_PEPPER", "").strip()):
        issues.append("审计加密需同时配置 KB_KEK_BASE64 与 KB_AUDIT_PII_PEPPER")
    if env.get("KB_AUDIT_PII_PEPPER") and not env.get("KB_SUPPRESSION_PEPPER"):
        warnings.append("配置了 KB_AUDIT_PII_PEPPER 但未配置 KB_SUPPRESSION_PEPPER")

    if env.get("KB_KMS_PROVIDER", "").strip().lower() == "vault":
        if not env.get("KB_VAULT_ADDR", "").strip() or not env.get("KB_VAULT_TOKEN", "").strip():
            issues.append("KB_KMS_PROVIDER=vault 需要 KB_VAULT_ADDR 与 KB_VAULT_TOKEN")

    s3_keys = ("KB_S3_ENDPOINT", "KB_S3_ACCESS_KEY_ID", "KB_S3_SECRET_ACCESS_KEY")
    if any(env.get(key, "").strip() for key in s3_keys):
        missing = [key for key in s3_keys if not env.get(key, "").strip()]
        if missing:
            issues.append(f"S3 原文存储配置不完整，缺少：{', '.join(missing)}")

    if env.get("KB_WECOM_WEBHOOK_URL") and not env.get("KB_WECOM_TOKEN"):
        warnings.append("企微回推已配置但未配置 KB_WECOM_TOKEN（webhook 不验签）")
    if env.get("KB_SLACK_BOT_TOKEN") and not env.get("KB_SLACK_SIGNING_SECRET"):
        warnings.append("Slack 回推已配置但未配置 KB_SLACK_SIGNING_SECRET（webhook 不验签）")

    if env.get("KB_VECTOR_STORE", "").strip().lower() == "qdrant":
        if not env.get("KB_QDRANT_URL", "").strip():
            issues.append("KB_VECTOR_STORE=qdrant 需要 KB_QDRANT_URL")

    return {"ok": not issues, "issues": issues, "warnings": warnings}


async def check_database(dsn: str | None = None) -> dict[str, object]:
    resolved = dsn or dsn_from_env()
    conn = await asyncpg.connect(resolved)
    try:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    finally:
        await conn.close()
    tables = {str(row["table_name"]) for row in rows}
    issues: list[str] = []
    if len(tables) != EXPECTED_TABLE_COUNT:
        issues.append(
            f"表数 {len(tables)} 与预期 {EXPECTED_TABLE_COUNT} 不一致，请应用全部迁移"
        )
    missing = sorted(set(REQUIRED_TABLES) - tables)
    if missing:
        issues.append(f"缺少关键表/迁移：{', '.join(missing)}")
    return {"ok": not issues, "issues": issues, "table_count": len(tables)}


def main(argv: list[str] | None = None) -> int:
    del argv
    env_report = check_env(os.environ)
    db_report = asyncio.run(check_database())
    report = {
        "ok": bool(env_report["ok"]) and bool(db_report["ok"]),
        "env": env_report,
        "database": db_report,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1



if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
