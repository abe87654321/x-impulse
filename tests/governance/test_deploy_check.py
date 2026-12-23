"""部署前自检：环境配置校验与数据库迁移校验。"""

from __future__ import annotations

from kb.deploy_check import check_env


def test_deploy_check_env_catches_pairs_and_bad_flag():
    assert check_env({})["ok"] is True
    half_audit = check_env({"KB_KEK_BASE64": "abc"})
    assert half_audit["ok"] is False
    assert any("KB_AUDIT_PII_PEPPER" in issue for issue in half_audit["issues"])

    bad_retain = check_env({"KB_RETAIN_RAW_QUESTIONS": "maybe"})
    assert bad_retain["ok"] is False

    vault = check_env({"KB_KMS_PROVIDER": "vault"})
    assert vault["ok"] is False
    s3 = check_env({"KB_S3_ENDPOINT": "http://s3"})
    assert s3["ok"] is False
    qdrant = check_env({"KB_VECTOR_STORE": "qdrant"})
    assert qdrant["ok"] is False

    warnings = check_env(
        {
            "KB_KEK_BASE64": "abc",
            "KB_AUDIT_PII_PEPPER": "p",
            "KB_WECOM_WEBHOOK_URL": "http://x",
        }
    )
    assert warnings["ok"] is True
    assert warnings["warnings"]
