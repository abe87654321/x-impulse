"""查询理解 —— FR-04-01。

纯函数、确定性规则实现（不依赖模型）：
- 意图识别：fact / procedure / comparison / enumeration / chitchat / other
- 时间归一化：中文相对时间 → 绝对日期或日期区间（YYYY-MM-DD / YYYY-MM-DD~YYYY-MM-DD）
- 指代消解：提供会话历史时，把指代词替换为上一轮问题识别出的主题词

调用方显式传入 `now`，模块内不读取系统时钟。
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

IntentClass = Literal["fact", "procedure", "comparison", "enumeration", "chitchat", "other"]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")

_CHITCHAT_RE = re.compile(
    r"^\s*(?:你好|您好|嗨|哈喽|hi|hello|hey|谢谢|感谢|多谢|再见|拜拜|thanks|thank you)"
    r"[!！。.,，？?\s]*$",
    re.IGNORECASE,
)

_COMPARISON_MARKERS = ("对比", "区别", "差异", "不同", "相比", "还是", "哪个更", "哪个好", "比较")
_PROCEDURE_MARKERS = ("怎么办", "怎么", "如何", "步骤", "流程", "怎么操作", "怎样", "办理")
_ENUMERATION_MARKERS = ("哪些", "列出", "列举", "清单", "都有什么", "哪几种", "哪几类")

_RELATIVE_RE = re.compile(
    r"(?P<recent>(?:最近|近)\d+(?:天|周|个月|月|年))"
    r"|(?P<ago>\d+(?:天|周|个月|月|年)前)"
    r"|(?P<fixed>今天|昨天|昨日|前天|明天|后天|本周|这周|上周|本月|这个月|上个月|上月|今年|去年|明年)"
)

_PRONOUNS = ("它们", "它", "这个", "那个", "这项", "那项", "前者", "后者")

_TOPIC_SUFFIXES = (
    "是什么",
    "是多少",
    "怎么办",
    "怎么样",
    "有哪些",
    "怎么",
    "如何",
    "吗",
)

_LEADING_FILLERS = ("请问一下", "请问", "那么", "那")
_LEADING_POSSESSIVES = ("我们的", "我司的", "公司的", "本公司的")

_PUNCTUATION = " \t\r\n？?。.!！"


@dataclass(frozen=True)
class ResolvedTime:
    expression: str
    start: date
    end: date


@dataclass(frozen=True)
class QueryUnderstanding:
    original: str
    normalized: str
    intent: IntentClass
    lang: str
    time_expressions: tuple[ResolvedTime, ...] = ()


def understand_query(
    question: str,
    *,
    now: datetime,
    history: Sequence[str] = (),
) -> QueryUnderstanding:
    """对单个问题做查询理解；`history` 为按时间升序的历史提问文本（末项为上一轮）。"""
    today = now.date()
    resolved_expressions: list[ResolvedTime] = []

    def _replace(match: re.Match[str]) -> str:
        expression = match.group(0)
        resolved = _resolve_time(expression, today)
        if resolved is None:
            return expression
        start, end = resolved
        resolved_expressions.append(ResolvedTime(expression=expression, start=start, end=end))
        return _format_range(start, end)

    normalized = _RELATIVE_RE.sub(_replace, question)
    normalized = _resolve_coreference(normalized, history)
    return QueryUnderstanding(
        original=question,
        normalized=normalized,
        intent=_classify_intent(question),
        lang=_detect_lang(question),
        time_expressions=tuple(resolved_expressions),
    )


def _classify_intent(question: str) -> IntentClass:
    text = question.strip()
    if not text:
        return "other"
    if _CHITCHAT_RE.match(text):
        return "chitchat"
    if any(marker in text for marker in _COMPARISON_MARKERS):
        return "comparison"
    if any(marker in text for marker in _PROCEDURE_MARKERS):
        return "procedure"
    if any(marker in text for marker in _ENUMERATION_MARKERS):
        return "enumeration"
    return "fact"


def _detect_lang(question: str) -> str:
    if _CJK_RE.search(question):
        return "zh"
    if _LATIN_RE.search(question):
        return "en"
    return "und"


def _resolve_time(expression: str, today: date) -> tuple[date, date] | None:
    fixed: dict[str, Callable[[date], tuple[date, date] | None]] = {
        "今天": lambda d: (d, d),
        "昨天": lambda d: (d - timedelta(days=1), d - timedelta(days=1)),
        "昨日": lambda d: (d - timedelta(days=1), d - timedelta(days=1)),
        "前天": lambda d: (d - timedelta(days=2), d - timedelta(days=2)),
        "明天": lambda d: (d + timedelta(days=1), d + timedelta(days=1)),
        "后天": lambda d: (d + timedelta(days=2), d + timedelta(days=2)),
        "本周": lambda d: _week_range(d),
        "这周": lambda d: _week_range(d),
        "上周": lambda d: _week_range(d - timedelta(days=7)),
        "本月": lambda d: _month_range(d.year, d.month),
        "这个月": lambda d: _month_range(d.year, d.month),
        "上月": lambda d: _previous_month_range(d),
        "上个月": lambda d: _previous_month_range(d),
        "今年": lambda d: (date(d.year, 1, 1), date(d.year, 12, 31)),
        "去年": lambda d: (date(d.year - 1, 1, 1), date(d.year - 1, 12, 31)),
        "明年": lambda d: (date(d.year + 1, 1, 1), date(d.year + 1, 12, 31)),
    }
    handler = fixed.get(expression)
    if handler is not None:
        return handler(today)

    recent = re.fullmatch(r"(?:最近|近)(\d+)(天|周|个月|月|年)", expression)
    if recent is not None:
        count = int(recent.group(1))
        if count <= 0:
            return None
        unit = recent.group(2)
        if unit == "天":
            return (today - timedelta(days=count - 1), today)
        if unit == "周":
            return (today - timedelta(days=7 * count - 1), today)
        if unit in {"月", "个月"}:
            return (_add_months(today, -count), today)
        return (_add_months(today, -12 * count), today)

    ago = re.fullmatch(r"(\d+)(天|周|个月|月|年)前", expression)
    if ago is not None:
        count = int(ago.group(1))
        if count <= 0:
            return None
        unit = ago.group(2)
        if unit == "天":
            day = today - timedelta(days=count)
        elif unit == "周":
            day = today - timedelta(days=7 * count)
        elif unit in {"月", "个月"}:
            day = _add_months(today, -count)
        else:
            day = _add_months(today, -12 * count)
        return (day, day)

    return None


def _week_range(day: date) -> tuple[date, date]:
    monday = day - timedelta(days=day.weekday())
    return (monday, monday + timedelta(days=6))


def _month_range(year: int, month: int) -> tuple[date, date]:
    last_day = calendar.monthrange(year, month)[1]
    return (date(year, month, 1), date(year, month, last_day))


def _previous_month_range(day: date) -> tuple[date, date]:
    year, month = (day.year - 1, 12) if day.month == 1 else (day.year, day.month - 1)
    return _month_range(year, month)


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + (day.month - 1) + months
    year, month_zero_based = divmod(total, 12)
    month = month_zero_based + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def _format_range(start: date, end: date) -> str:
    if start == end:
        return start.isoformat()
    return f"{start.isoformat()}~{end.isoformat()}"


def _resolve_coreference(question: str, history: Sequence[str]) -> str:
    if not history:
        return question
    topic, _ = split_question(history[-1])
    if topic is None:
        return question
    for pronoun in _PRONOUNS:
        if pronoun in question:
            return question.replace(pronoun, topic, 1)
    return question


def split_question(question: str) -> tuple[str | None, str]:
    """剥离问句后缀，返回 (主题词, 首个被剥离的问句后缀)。

    无问句后缀且无法剥离语气词 `呢` 时返回 (None, "")，调用方不得猜测主题。
    """
    text = question.strip(_PUNCTUATION)
    for filler in _LEADING_FILLERS + _LEADING_POSSESSIVES:
        if text.startswith(filler):
            text = text[len(filler) :].lstrip()
            break
    removed = False
    if text.endswith("呢"):
        text = text[:-1].rstrip()
        removed = True
    suffix_found = ""
    while True:
        for suffix in _TOPIC_SUFFIXES:
            if text.endswith(suffix):
                text = text[: -len(suffix)].rstrip()
                if not suffix_found:
                    suffix_found = suffix
                removed = True
                break
        else:
            break
    if not removed or not text:
        return None, ""
    return text, suffix_found


__all__ = [
    "IntentClass",
    "QueryUnderstanding",
    "ResolvedTime",
    "split_question",
    "understand_query",
]
