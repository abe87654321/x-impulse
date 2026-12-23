"""FR-04-01 查询理解：意图识别、时间归一化、指代消解。"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from kb.retrieval.query_understanding import ResolvedTime, understand_query

NOW = datetime(2026, 12, 23, 4, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("报销标准是什么？", "fact"),
        ("VPN 连不上怎么办？", "procedure"),
        ("国际差旅和国内差旅的区别是什么？", "comparison"),
        ("公司有哪些报销类型？", "enumeration"),
        ("你好", "chitchat"),
        ("", "other"),
    ],
)
def test_intent_classification(question: str, intent: str) -> None:
    assert understand_query(question, now=NOW).intent == intent


@pytest.mark.parametrize(
    ("question", "expression", "normalized", "start", "end"),
    [
        (
            "今天有哪些报销单？",
            "今天",
            "2026-12-23有哪些报销单？",
            date(2026, 12, 23),
            date(2026, 12, 23),
        ),
        (
            "昨天提交的报销单",
            "昨天",
            "2026-12-22提交的报销单",
            date(2026, 12, 22),
            date(2026, 12, 22),
        ),
        (
            "前天提交的报销单",
            "前天",
            "2026-12-21提交的报销单",
            date(2026, 12, 21),
            date(2026, 12, 21),
        ),
        (
            "上个月的报销制度",
            "上个月",
            "2026-11-01~2026-11-30的报销制度",
            date(2026, 11, 1),
            date(2026, 11, 30),
        ),
        (
            "本周的会议纪要",
            "本周",
            "2026-12-21~2026-12-27的会议纪要",
            date(2026, 12, 21),
            date(2026, 12, 27),
        ),
        (
            "去年发布的制度",
            "去年",
            "2025-01-01~2025-12-31发布的制度",
            date(2025, 1, 1),
            date(2025, 12, 31),
        ),
        (
            "最近30天的报销单",
            "最近30天",
            "2026-11-24~2026-12-23的报销单",
            date(2026, 11, 24),
            date(2026, 12, 23),
        ),
        (
            "最近3个月的政策",
            "最近3个月",
            "2026-09-23~2026-12-23的政策",
            date(2026, 9, 23),
            date(2026, 12, 23),
        ),
        (
            "3天前的公告",
            "3天前",
            "2026-12-20的公告",
            date(2026, 12, 20),
            date(2026, 12, 20),
        ),
    ],
)
def test_time_normalization(
    question: str,
    expression: str,
    normalized: str,
    start: date,
    end: date,
) -> None:
    result = understand_query(question, now=NOW)

    assert result.normalized == normalized
    assert result.time_expressions == (ResolvedTime(expression=expression, start=start, end=end),)


def test_no_relative_time_keeps_question():
    result = understand_query("报销标准是什么？", now=NOW)

    assert result.normalized == "报销标准是什么？"
    assert result.time_expressions == ()


def test_coreference_resolved_from_previous_turn():
    result = understand_query("它的时限是多久？", now=NOW, history=["报销标准是什么？"])

    assert result.normalized == "报销标准的时限是多久？"


def test_coreference_without_history_keeps_pronoun():
    result = understand_query("它的时限是多久？", now=NOW)

    assert result.normalized == "它的时限是多久？"


def test_this_month_is_time_not_coreference():
    result = understand_query("这个月的报销制度", now=NOW, history=["报销标准是什么？"])

    assert result.normalized == "2026-12-01~2026-12-31的报销制度"


def test_coreference_skipped_when_previous_turn_has_no_topic():
    result = understand_query("它的时限是多久？", now=NOW, history=["你好"])

    assert result.normalized == "它的时限是多久？"


def test_language_detection():
    assert understand_query("报销标准是什么？", now=NOW).lang == "zh"
    assert understand_query("What is the VPN policy?", now=NOW).lang == "en"


def test_empty_question():
    result = understand_query("", now=NOW)

    assert result.normalized == ""
    assert result.intent == "other"
