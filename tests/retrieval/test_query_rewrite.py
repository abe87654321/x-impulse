"""FR-04-02 查询改写：结合会话上下文把追问改写为独立完整查询。"""

from __future__ import annotations

from kb.retrieval.query_rewrite import rewrite_query


def test_no_history_keeps_question() -> None:
    result = rewrite_query("那国际差旅呢", history=[])

    assert result.rewritten == "那国际差旅呢"
    assert result.is_follow_up is False


def test_standalone_question_not_rewritten() -> None:
    result = rewrite_query("国际差旅的报销标准是什么？", history=["我们的报销标准是什么？"])

    assert result.rewritten == "国际差旅的报销标准是什么？"
    assert result.is_follow_up is False


def test_elliptical_follow_up_combines_with_previous_topic() -> None:
    result = rewrite_query("那国际差旅呢", history=["我们的报销标准是什么？"])

    assert result.rewritten == "国际差旅的报销标准是什么"
    assert result.is_follow_up is True


def test_follow_up_with_ni_suffix() -> None:
    result = rewrite_query("国际差旅呢？", history=["报销标准是什么？"])

    assert result.rewritten == "国际差旅的报销标准是什么"


def test_follow_up_with_own_question_suffix() -> None:
    result = rewrite_query("那国际差旅怎么办？", history=["报销标准是什么？"])

    assert result.rewritten == "国际差旅的报销标准怎么办"


def test_follow_up_with_de_ending() -> None:
    result = rewrite_query("那国际差旅的呢", history=["报销标准是什么？"])

    assert result.rewritten == "国际差旅的报销标准是什么"


def test_only_recent_ten_turns_are_used() -> None:
    history = ["报销标准是什么？"] + ["会议纪要是什么？"] * 10

    result = rewrite_query("那国际差旅呢", history=history)

    assert result.rewritten == "国际差旅的会议纪要是什么"


def test_previous_turn_without_topic_is_not_used() -> None:
    result = rewrite_query("那国际差旅呢", history=["你好"])

    assert result.rewritten == "那国际差旅呢"
    assert result.is_follow_up is False
