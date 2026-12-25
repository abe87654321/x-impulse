"""抽取式生成器 —— 无模型时的演示/兜底实现。

从召回证据中挑选与问题最相关的行（含少量上下文），逐句标注 [n] 引用；
它不会产生幻觉，但也谈不上"生成"；仅用于链路演示与离线回归。
生产使用 `OpenAICompatibleGenerator`。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from kb.retrieval.bm25 import lexical_terms
from kb.retrieval.models import RetrievedChunk


class ExtractiveGenerator:
    def __init__(self, *, max_evidence: int = 3) -> None:
        if max_evidence <= 0:
            raise ValueError("max_evidence 必须 > 0")
        self._max_evidence = max_evidence

    def _snippet_lines(self, question: str, content: str) -> list[str]:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if not lines:
            return []
        terms = set(lexical_terms(question))
        if not terms:
            return lines[:2]
        best_index = -1
        best_score = 0
        for index, line in enumerate(lines):
            score = sum(1 for term in terms if term in line)
            if score > best_score:
                best_score = score
                best_index = index
        if best_index < 0:
            return lines[:2]
        return lines[best_index : best_index + 3]

    async def generate(self, question: str, evidence: Sequence[RetrievedChunk]) -> str:
        terms = set(lexical_terms(question))
        candidates: list[tuple[int, int, str]] = []
        for index, item in enumerate(evidence[: self._max_evidence], start=1):
            lines = self._snippet_lines(question, item.record.content)
            if not lines:
                continue
            block = "\n".join(f"{line}[{index}]" for line in lines)
            score = sum(1 for term in terms if term in item.record.content)
            candidates.append((score, -index, block))
        if not candidates:
            return ""
        candidates.sort(reverse=True)
        return candidates[0][2]

    async def generate_stream(
        self, question: str, evidence: Sequence[RetrievedChunk]
    ) -> AsyncIterator[str]:
        """逐字输出，保持与 `generate` 相同的内容（FR-05-12）。"""
        raw = await self.generate(question, evidence)
        for char in raw:
            yield char


__all__ = ["ExtractiveGenerator"]
