"""FR-10 评测与质量运营：评测集管理、自动评测、回归对比、反馈转评测集。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.evaluation_ops import (
    EvaluationAnswer,
    EvaluationError,
    EvaluationNotFound,
    EvaluationService,
    InMemoryEvaluationRepository,
)

NOW = datetime(2026, 12, 23, tzinfo=UTC)


class _Runner:
    def __init__(self, answers: dict[str, EvaluationAnswer]) -> None:
        self.answers = answers
        self.questions: list[str] = []

    async def run_case(self, ctx, question):  # noqa: ANN001, ANN201
        del ctx
        self.questions.append(question)
        return self.answers[question]


def _service(
    runner: _Runner | None = None,
) -> tuple[EvaluationService, InMemoryEvaluationRepository]:
    repo = InMemoryEvaluationRepository()
    service = EvaluationService(repo, runner=runner, clock=lambda: NOW)
    return service, repo


async def test_eval_cases_redact_pii_and_keep_expected_evidence():
    service, _ = _service()
    eval_set = await service.create_set("t1", name="回归集", version="v1")
    case = await service.add_case(
        "t1",
        eval_set.set_id,
        question="我的手机 13800138000 报销多少？",
        expected_answer="联系 alice@example.com",
        expected_chunk_ids=["chk_1"],
        scenario="S-01",
    )
    assert "13800138000" not in case.question
    assert "[PHONE]" in case.question
    assert case.expected_answer is not None
    assert "alice@example.com" not in case.expected_answer
    assert case.pii_redacted is True
    assert case.expected_chunk_ids == ("chk_1",)
    assert case.scenario == "S-01"


async def test_eval_run_metrics_and_bad_case_attribution():
    answers = {
        "合格问题？": EvaluationAnswer(
            answer_text="答案。",
            refused=False,
            retrieved_chunk_ids=("chk_1",),
            cited_chunk_ids=("chk_1",),
        ),
        "无知识问题？": EvaluationAnswer(
            answer_text="拒答", refused=True, retrieved_chunk_ids=(), cited_chunk_ids=()
        ),
        "错误引用问题？": EvaluationAnswer(
            answer_text="答案。",
            refused=False,
            retrieved_chunk_ids=("chk_3",),
            cited_chunk_ids=(),
        ),
    }
    runner = _Runner(answers)
    service, _ = _service(runner)
    eval_set = await service.create_set("t1", name="集", version="v1")
    await service.add_case("t1", eval_set.set_id, "合格问题？", expected_chunk_ids=["chk_1"])
    await service.add_case(
        "t1", eval_set.set_id, "无知识问题？", expected_chunk_ids=["chk_2"], scenario="S-02"
    )
    await service.add_case("t1", eval_set.set_id, "错误引用问题？", expected_chunk_ids=["chk_3"])

    run = await service.run("t1", eval_set.set_id, ctx=object(), label="bm25=0.65")

    assert run.metrics["case_count"] == 3
    assert run.metrics["hit_rate"] == pytest.approx(2 / 3)
    assert run.metrics["citation_correct_rate"] == pytest.approx(1 / 3)
    assert run.metrics["hallucination_rate"] == pytest.approx(1 / 3)
    assert run.metrics["refusal_rate"] == pytest.approx(1 / 3)
    outcomes = {item["question"]: item for item in run.results}
    assert outcomes["合格问题？"]["failure_stage"] is None
    assert outcomes["无知识问题？"]["failure_stage"] == "knowledge_missing"
    assert outcomes["错误引用问题？"]["failure_stage"] == "generation_failure"
    assert "S-02" in run.metrics["by_scenario"]


async def test_eval_regression_compare_detects_decay():
    runner = _Runner(
        {
            "q1": EvaluationAnswer("a", False, ("c1",), ("c1",)),
            "q2": EvaluationAnswer("a", False, ("c2",), ("c2",)),
        }
    )
    service, _ = _service(runner)
    eval_set = await service.create_set("t1", name="集", version="v1")
    await service.add_case("t1", eval_set.set_id, "q1", expected_chunk_ids=["c1"])
    await service.add_case("t1", eval_set.set_id, "q2", expected_chunk_ids=["c2"])
    baseline = await service.run("t1", eval_set.set_id, ctx=object(), label="base")

    runner.answers["q2"] = EvaluationAnswer("拒答", True, (), ())
    candidate = await service.run("t1", eval_set.set_id, ctx=object(), label="new")
    report = await service.compare("t1", baseline.run_id, candidate.run_id)

    assert report.regressed is True
    assert "hit_rate" in report.regressions
    assert report.deltas["hit_rate"] == pytest.approx(-0.5)


async def test_case_from_feedback_requires_retained_question_and_redacts():
    service, repo = _service()
    eval_set = await service.create_set("t1", name="反馈集", version="v1")
    repo.add_feedback_context(
        "t1", "fb_1", question_raw="联系 13800138000 为什么被拒？", answer_text="电话 13900139000"
    )
    case = await service.add_case_from_feedback(
        "t1", eval_set.set_id, "fb_1", expected_chunk_ids=["chk_9"]
    )
    assert "13800138000" not in case.question
    assert case.expected_answer is not None and "13900139000" not in case.expected_answer
    assert case.expected_chunk_ids == ("chk_9",)

    repo.add_feedback_context("t1", "fb_2", question_raw=None, answer_text="答案")
    with pytest.raises(EvaluationError):
        await service.add_case_from_feedback("t1", eval_set.set_id, "fb_2")
    with pytest.raises(EvaluationNotFound):
        await service.add_case_from_feedback("t1", eval_set.set_id, "fb_missing")


async def test_eval_validation_errors():
    service, _ = _service()
    with pytest.raises(EvaluationNotFound):
        await service.get_set("t1", "set_missing")
    with pytest.raises(EvaluationError):
        await service.create_set("t1", name="", version="v1")
    eval_set = await service.create_set("t1", name="集", version="v1")
    with pytest.raises(EvaluationError):
        await service.run("t1", eval_set.set_id, ctx=object())
