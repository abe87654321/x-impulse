"""查询改写 —— FR-04-02。

结合会话上下文把省略式追问改写为独立完整查询。纯函数、确定性规则：
未命中追问特征的问题原样返回，避免改写独立问题。
会话历史由调用方提供（默认不落库原文，FR-12-16），只取最近 MAX_HISTORY_TURNS 轮。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from kb.retrieval.query_understanding import split_question

MAX_HISTORY_TURNS = 10

_CONTINUATION_PREFIXES = ("那么", "那", "还有", "另外", "换成")
_PUNCTUATION = " \t\r\n？?。.!！"


@dataclass(frozen=True)
class QueryRewrite:
    original: str
    rewritten: str
    is_follow_up: bool


def rewrite_query(question: str, *, history: Sequence[str] = ()) -> QueryRewrite:
    """仅使用最近 MAX_HISTORY_TURNS 轮历史；上一轮无主题词时不改写。"""
    recent = list(history)[-MAX_HISTORY_TURNS:]
    stripped = question.strip()
    if not recent or not stripped:
        return QueryRewrite(original=question, rewritten=question, is_follow_up=False)
    if not _is_follow_up(stripped):
        return QueryRewrite(original=question, rewritten=question, is_follow_up=False)
    previous_topic, previous_suffix = split_question(recent[-1])
    if previous_topic is None:
        return QueryRewrite(original=question, rewritten=question, is_follow_up=False)
    fragment, current_suffix = _strip_continuation(stripped)
    if not fragment:
        return QueryRewrite(original=question, rewritten=question, is_follow_up=False)
    if fragment.endswith("的"):
        rewritten = f"{fragment}{previous_topic}"
    else:
        rewritten = f"{fragment}的{previous_topic}"
    rewritten += current_suffix or previous_suffix
    return QueryRewrite(original=question, rewritten=rewritten, is_follow_up=True)


def _is_follow_up(question: str) -> bool:
    text = question.lstrip()
    if text.startswith(_CONTINUATION_PREFIXES):
        return True
    return text.rstrip(_PUNCTUATION).endswith("呢")


def _strip_continuation(question: str) -> tuple[str, str]:
    text = question.strip()
    for prefix in _CONTINUATION_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :].lstrip()
            break
    topic, suffix = split_question(text)
    if topic is not None:
        return topic, suffix
    return text.strip(_PUNCTUATION), ""


__all__ = [
    "MAX_HISTORY_TURNS",
    "QueryRewrite",
    "rewrite_query",
]
