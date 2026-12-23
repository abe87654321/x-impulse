"""FR-12-16 留存开关的显式配置解析（默认关闭）。"""

from __future__ import annotations

import pytest

from kb.api.chat_service import retain_raw_questions_from_env


def test_retention_flag_defaults_off_and_parses_explicit_values() -> None:
    assert retain_raw_questions_from_env({}) is False
    assert retain_raw_questions_from_env({"KB_RETAIN_RAW_QUESTIONS": "false"}) is False
    assert retain_raw_questions_from_env({"KB_RETAIN_RAW_QUESTIONS": "0"}) is False
    assert retain_raw_questions_from_env({"KB_RETAIN_RAW_QUESTIONS": "true"}) is True
    assert retain_raw_questions_from_env({"KB_RETAIN_RAW_QUESTIONS": "ON"}) is True


def test_retention_flag_rejects_ambiguous_values() -> None:
    with pytest.raises(ValueError):
        retain_raw_questions_from_env({"KB_RETAIN_RAW_QUESTIONS": "maybe"})
