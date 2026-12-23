"""FR-05-14 敏感内容策略：脱敏 / 拒答 / 告警。"""

from __future__ import annotations

from kb.generation.citations import Answer, BoundSentence, Citation
from kb.generation.content_policy import (
    SENSITIVE_REFUSAL,
    ContentRule,
    apply_content_policy,
    apply_sentence_policy,
)


def _citation() -> Citation:
    return Citation(
        sentence_index=0,
        chunk_id="chk",
        doc_id="doc",
        page_no=1,
        section_path=None,
        clause_no=None,
        char_start=0,
        char_end=2,
        chunk_content_hash="h",
        chunk_version="1",
        doc_version="1",
    )


def _answer(text: str) -> Answer:
    citation = _citation()
    sentence = BoundSentence(sentence_index=0, text=text, citations=(citation,))
    return Answer(
        text=text,
        sentences=(sentence,),
        citations=(citation,),
        refused=False,
        refusal_reason=None,
    )


def test_redacts_matched_words_and_reports_hits() -> None:
    rules = (ContentRule(word="报销", strategy="redact"),)

    answer, hits = apply_content_policy(_answer("报销标准是 500 元。"), rules)

    assert answer.refused is False
    assert answer.text == "***标准是 500 元。"
    assert answer.sentences[0].text == "***标准是 500 元。"
    assert hits == ("报销",)


def test_refuse_rule_replaces_answer_without_citations() -> None:
    rules = (ContentRule(word="密码", strategy="refuse"),)

    answer, hits = apply_content_policy(_answer("系统密码是 abc。"), rules)

    assert answer.refused is True
    assert answer.refusal_reason == "sensitive_content"
    assert answer.text == SENSITIVE_REFUSAL
    assert answer.citations == ()
    assert hits == ("密码",)


def test_alert_rule_keeps_answer_and_reports_hit() -> None:
    rules = (ContentRule(word="内部", strategy="alert"),)

    answer, hits = apply_content_policy(_answer("仅内部参考。"), rules)

    assert answer.text == "仅内部参考。"
    assert answer.refused is False
    assert hits == ("内部",)


def test_sentence_policy_redacts_and_refuses_per_sentence() -> None:
    rules = (
        ContentRule(word="机密", strategy="redact"),
        ContentRule(word="密码", strategy="refuse"),
    )

    text, refused, hits = apply_sentence_policy("这是机密信息。", rules)
    assert (text, refused, hits) == ("这是***信息。", False, ("机密",))

    text, refused, hits = apply_sentence_policy("密码是 123。", rules)
    assert (text, refused, hits) == (SENSITIVE_REFUSAL, True, ("密码",))
