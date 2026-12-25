"""抽取式生成器：优先选与问题相关的行并逐行标注引用。"""

from __future__ import annotations

from dataclasses import replace

from kb.generation.citations import CitationBinder
from kb.generation.extractive import ExtractiveGenerator
from kb.retrieval.models import RetrievedChunk
from tests.retrieval.fakes import make_record


def _evidence(chunk_id: str, content: str) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            record=replace(make_record(chunk_id), content=content),
            score=1.0,
        )
    ]


async def test_extractive_picks_relevant_lines_and_drops_noise():
    content = (
        "## 第四章 报销流程与时限\n"
        "**第十九条** 报销时限：\n"
        "- 当月费用原则上于次月【10】日前提交；\n"
        "- 跨月报销须注明原因并经直属上级确认；\n"
        "---\n"
        "> 使用说明（导入知识库前请删除本段）：建议拆分导入。\n"
    )
    generator = ExtractiveGenerator()

    raw = await generator.generate("报销时限是多久？", _evidence("c1", content))

    assert "第十九条" in raw
    assert "次月【10】日前提交" in raw
    assert "使用说明" not in raw
    answer = CitationBinder(_evidence("c1", content)).bind(raw)
    assert answer.refused is False
    assert "次月【10】日前提交" in answer.text
    assert answer.citations and answer.citations[0].chunk_id == "c1"


async def test_extractive_falls_back_when_question_has_no_term_overlap():
    generator = ExtractiveGenerator()

    raw = await generator.generate("问题", _evidence("c1", "content of c1"))

    assert raw.startswith("content of c1[1]")
