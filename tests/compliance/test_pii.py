"""PII 识别：数字类规则不得误判十六进制标识符/哈希中的数字片段。"""

from __future__ import annotations

from kb.compliance.pii import detect_pii


def test_numeric_pii_not_detected_inside_hex_identifiers():
    # 真实撞库：这个 query_id 中 17 位连续数字曾被误判为银行卡号，
    # 导致审计 payload 被判含 PII 而拒绝写入。
    assert detect_pii("qry_f8860c475a7b4f93977740544000774f") == []
    assert detect_pii("ans_01234567890123456789012345678901") == []


def test_numeric_pii_still_detected_in_normal_text():
    assert [item.subject_type for item in detect_pii("联系 13800138000")] == ["phone_cn"]
    assert [item.subject_type for item in detect_pii("卡号：6222021234567890。")] == ["bank_card"]
    assert [item.subject_type for item in detect_pii("身份证 11010119900307723X")] == ["id_card_cn"]
