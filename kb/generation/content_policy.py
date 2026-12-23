"""敏感内容管控 —— FR-05-14。

按管理面配置的敏感词策略处理生成结果：`redact`（脱敏为 ***）、`refuse`（拒答）、
`alert`（保留内容并记入审计命中列表）。匹配大小写不敏感。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from kb.generation.citations import Answer, BoundSentence

ContentStrategy = Literal["redact", "refuse", "alert"]
CONTENT_STRATEGIES = frozenset({"redact", "refuse", "alert"})
SENSITIVE_REFUSAL = "内容命中敏感内容策略，已拒绝回答。"
REDACTION = "***"


@dataclass(frozen=True)
class ContentRule:
    word: str
    strategy: ContentStrategy


def matching_rules(text: str, rules: Sequence[ContentRule]) -> tuple[ContentRule, ...]:
    lowered = text.lower()
    return tuple(rule for rule in rules if rule.word.lower() in lowered)


def apply_content_policy(
    answer: Answer, rules: Sequence[ContentRule]
) -> tuple[Answer, tuple[str, ...]]:
    matched = matching_rules(answer.text, rules)
    if not matched:
        return answer, ()
    hits = tuple(sorted({rule.word for rule in matched}))
    if any(rule.strategy == "refuse" for rule in matched):
        return (
            Answer(
                text=SENSITIVE_REFUSAL,
                sentences=(),
                citations=(),
                refused=True,
                refusal_reason="sensitive_content",
            ),
            hits,
        )
    redactions = [rule.word for rule in matched if rule.strategy == "redact"]
    if not redactions:
        return answer, hits
    sentences = tuple(
        BoundSentence(
            sentence_index=sentence.sentence_index,
            text=_redact(sentence.text, redactions),
            citations=sentence.citations,
        )
        for sentence in answer.sentences
    )
    return (
        Answer(
            text=_redact(answer.text, redactions),
            sentences=sentences,
            citations=answer.citations,
            refused=answer.refused,
            refusal_reason=answer.refusal_reason,
        ),
        hits,
    )


def apply_sentence_policy(
    text: str, rules: Sequence[ContentRule]
) -> tuple[str, bool, tuple[str, ...]]:
    """流式逐句应用策略：返回 (处理后的句子, 是否拒答, 命中的敏感词)。"""
    matched = matching_rules(text, rules)
    if not matched:
        return text, False, ()
    hits = tuple(sorted({rule.word for rule in matched}))
    if any(rule.strategy == "refuse" for rule in matched):
        return SENSITIVE_REFUSAL, True, hits
    redactions = [rule.word for rule in matched if rule.strategy == "redact"]
    if not redactions:
        return text, False, hits
    return _redact(text, redactions), False, hits


def _redact(text: str, words: Sequence[str]) -> str:
    result = text
    for word in sorted(set(words), key=len, reverse=True):
        result = re.sub(re.escape(word), REDACTION, result, flags=re.IGNORECASE)
    return result


__all__ = [
    "CONTENT_STRATEGIES",
    "REDACTION",
    "SENSITIVE_REFUSAL",
    "ContentRule",
    "ContentStrategy",
    "apply_content_policy",
    "apply_sentence_policy",
    "matching_rules",
]
