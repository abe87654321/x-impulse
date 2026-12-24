"""端到端答案编排：检索 → 模型 → 逐句引用绑定 → 答案/拒答。

检索与生成都是可注入的，便于替换为真实后端而不改编排逻辑。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from kb.generation.citations import (
    DEFAULT_REFUSAL,
    DEFAULT_REFUSAL_EN,
    Answer,
    CitationBinder,
    Generator,
    StreamEvent,
)
from kb.generation.params import current_generation_params
from kb.governance.tracing import add_current_span
from kb.identity.permissions import DelegationContext
from kb.retrieval.models import RetrievedChunk
from kb.retrieval.pg_adapters import HybridRetrievalService
from kb.retrieval.service import RetrievalService


class EvidenceRetriever(Protocol):
    async def search(self, ctx: DelegationContext, query: str) -> Sequence[RetrievedChunk]: ...


class RetrievalServiceAdapter:
    """把持久层检索结果转成生成层需要的证据。"""

    def __init__(self, service: RetrievalService) -> None:
        self._service = service

    async def search(self, ctx: DelegationContext, query: str) -> Sequence[RetrievedChunk]:
        records = await asyncio.to_thread(self._service.search_chunks, ctx, query)
        return [RetrievedChunk(record=record, score=1.0) for record in records]


class HybridRetrievalAdapter:
    def __init__(self, service: HybridRetrievalService) -> None:
        self._service = service

    async def search(self, ctx: DelegationContext, query: str) -> Sequence[RetrievedChunk]:
        return await self._service.retrieve(ctx, query)


@dataclass(frozen=True)
class AnswerResult:
    answer: Answer
    evidence: tuple[RetrievedChunk, ...]


@dataclass(frozen=True)
class PreparedStream:
    evidence: tuple[RetrievedChunk, ...]
    events: AsyncIterator[StreamEvent]


class AnswerService:
    def __init__(
        self,
        retriever: EvidenceRetriever,
        generator: Generator,
        *,
        refusal_text: str = DEFAULT_REFUSAL,
    ) -> None:
        self._retriever = retriever
        self._generator = generator
        self._refusal_text = refusal_text

    async def answer(self, ctx: DelegationContext, question: str) -> Answer:
        result = await self.answer_with_evidence(ctx, question)
        return result.answer

    def _refusal_text_for_request(self) -> str:
        params = current_generation_params()
        if self._refusal_text == DEFAULT_REFUSAL and params is not None and params.language == "en":
            return DEFAULT_REFUSAL_EN
        return self._refusal_text

    async def answer_with_evidence(self, ctx: DelegationContext, question: str) -> AnswerResult:
        """同 `answer`，但把召回证据一并带回，供调用方做抽取检测（FR-16-02）。"""
        retrieval_started = time.monotonic()
        evidence = tuple(await self._retriever.search(ctx, question))
        add_current_span(
            "retrieval",
            (time.monotonic() - retrieval_started) * 1000,
            {"evidence_count": len(evidence)},
        )
        binder = CitationBinder(evidence, refusal_text=self._refusal_text_for_request())
        if not evidence:
            return AnswerResult(answer=binder.bind(""), evidence=evidence)
        generation_started = time.monotonic()
        raw = await self._generator.generate(question, evidence)
        add_current_span(
            "generation",
            (time.monotonic() - generation_started) * 1000,
            {"evidence_count": len(evidence)},
        )
        binding_started = time.monotonic()
        answer = binder.bind(raw)
        add_current_span(
            "citation_binding",
            (time.monotonic() - binding_started) * 1000,
            {"citation_count": len(answer.citations)},
        )
        return AnswerResult(answer=answer, evidence=evidence)

    async def prepare_stream(self, ctx: DelegationContext, question: str) -> PreparedStream:
        """先完成召回，再返回可与引用绑定并行的模型 token 流。"""
        retrieval_started = time.monotonic()
        evidence = tuple(await self._retriever.search(ctx, question))
        add_current_span(
            "retrieval",
            (time.monotonic() - retrieval_started) * 1000,
            {"evidence_count": len(evidence), "stream": True},
        )
        binder = CitationBinder(evidence, refusal_text=self._refusal_text_for_request())
        if not evidence:
            return PreparedStream(evidence=evidence, events=binder.bind_stream(_empty()))
        tokens = self._token_stream(question, evidence)
        return PreparedStream(evidence=evidence, events=binder.bind_stream(tokens))

    async def _token_stream(
        self, question: str, evidence: Sequence[RetrievedChunk]
    ) -> AsyncIterator[str]:
        started = time.monotonic()
        stream = getattr(self._generator, "generate_stream", None)
        if callable(stream):
            async for token in stream(question, evidence):
                yield token
            add_current_span(
                "generation",
                (time.monotonic() - started) * 1000,
                {"evidence_count": len(evidence), "stream": True},
            )
            return
        # 模型适配器不支持流式时退化为整段输出；引用绑定仍逐句校验，
        # 但首字延迟由整段生成长度决定，部署时应优先使用流式适配器。
        yield await self._generator.generate(question, evidence)
        add_current_span(
            "generation",
            (time.monotonic() - started) * 1000,
            {"evidence_count": len(evidence), "stream": True},
        )


async def _empty() -> AsyncIterator[str]:
    if False:  # pragma: no cover - 让函数成为异步生成器
        yield ""


__all__ = [
    "AnswerResult",
    "AnswerService",
    "EvidenceRetriever",
    "HybridRetrievalAdapter",
    "PreparedStream",
    "RetrievalServiceAdapter",
]
