"""对话服务 —— 会话、查询、答案、引用的持久化与审计。

FR-09-01 × FR-12-16：默认不落问题原文（raw_text 保持 NULL），
只存归一化哈希与长度。审计只记录 query_id / text_hash，不记录原文。

FR-16：每次提问先过分层限流；召回后做批量抽取检测。限流状态由
`RateLimiter` 注入，默认内存实现仅适合单进程开发。
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
import uuid
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

import asyncpg

from kb.audit.writer import AuditEvent, AuditStore
from kb.compliance.subject_index import SubjectIndexer
from kb.database import dsn_from_env
from kb.generation.answer_service import AnswerService
from kb.generation.citations import (
    DEFAULT_REFUSAL,
    Answer,
    BoundSentence,
    Citation,
    split_sentences,
)
from kb.generation.content_policy import (
    ContentRule,
    apply_content_policy,
    apply_sentence_policy,
)
from kb.generation.params import (
    GenerationParams,
    reset_generation_params,
    set_generation_params,
)
from kb.governance.metering import InMemoryUsageMeter, UsageMeter, usage_record
from kb.governance.rate_limit import ExtractionSignal, RateLimited, RateLimiter
from kb.governance.tracing import reset_current_trace, set_current_trace
from kb.identity.permissions import DelegationContext
from kb.retrieval.models import RetrievedChunk
from kb.retrieval.query_expansion import Glossary, expand_query
from kb.retrieval.query_rewrite import rewrite_query
from kb.retrieval.query_understanding import understand_query

if TYPE_CHECKING:
    from kb.governance.ai_compliance import AiComplianceService
    from kb.governance.content_safety import ContentSafetyService
    from kb.governance.curated_qa import CuratedQaRecord, CuratedQaService
    from kb.governance.human_intervention import HumanInterventionService
    from kb.governance.online_review import OnlineSamplingService
    from kb.governance.privacy_settings import PrivacySettingsService
    from kb.governance.retrieval_settings import RetrievalSettingsService
    from kb.governance.tracing import QueryTrace, QueryTracer

_SESSION_SQL = """
INSERT INTO sessions (session_id, tenant_id, principal_id, channel)
VALUES ($1, $2, $3, $4)
ON CONFLICT (session_id) DO UPDATE SET last_active_at = now()
"""

_QUERY_SQL = """
INSERT INTO queries
    (query_id, tenant_id, session_id, principal_id, actor_id, assurance_level,
     channel, text_hash, text_length, lang, intent_class, raw_text, rewritten_text)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
"""

_HISTORY_SQL = """
SELECT raw_text FROM queries
WHERE tenant_id = $1 AND session_id = $2 AND principal_id = $3
  AND raw_text IS NOT NULL
ORDER BY created_at DESC, query_id DESC
LIMIT 10
"""


def retain_raw_questions_from_env(environ: Mapping[str, str] | None = None) -> bool:
    """FR-12-16：默认不留存原文；只有显式开启（如 `KB_RETAIN_RAW_QUESTIONS=true`）才留存。"""
    env = os.environ if environ is None else environ
    raw = env.get("KB_RETAIN_RAW_QUESTIONS", "").strip().lower()
    if raw in {"", "0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    raise ValueError(f"KB_RETAIN_RAW_QUESTIONS 取值非法：{raw}")


_ANSWER_SQL = """
INSERT INTO answers
    (answer_id, tenant_id, query_id, text, refused, refusal_reason,
     model_name, model_version, latency_ms, ttft_ms)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
"""

_CITATION_SQL = """
INSERT INTO citations
    (citation_id, tenant_id, answer_id, sentence_index, chunk_id, doc_id,
     page_no, section_path, clause_no, char_start, char_end,
     chunk_content_hash, chunk_version, doc_version)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
"""


@dataclass(frozen=True)
class ChatResult:
    session_id: str
    query_id: str
    answer_id: str
    answer: Answer


@dataclass(frozen=True)
class ChatStreamEvent:
    kind: Literal["sentence", "refusal", "done", "error"]
    text: str = ""
    sentence_index: int | None = None
    citations: tuple[Citation, ...] = ()
    session_id: str | None = None
    query_id: str | None = None
    answer_id: str | None = None
    refused: bool | None = None
    error: str | None = None


class ChatService:
    def __init__(
        self,
        answers: AnswerService,
        *,
        audit: AuditStore | None = None,
        model_name: str = "unknown",
        model_version: str = "v1",
        dsn: str | None = None,
        rate_limiter: RateLimiter | None = None,
        meter: UsageMeter | None = None,
        subject_indexer: SubjectIndexer | None = None,
        clock: Callable[[], datetime] | None = None,
        glossary: Glossary | None = None,
        retrieval_settings: RetrievalSettingsService | None = None,
        retain_raw_questions: bool = False,
        privacy_settings: PrivacySettingsService | None = None,
        content_safety: ContentSafetyService | None = None,
        curated_qa: CuratedQaService | None = None,
        ai_compliance: AiComplianceService | None = None,
        human_intervention: HumanInterventionService | None = None,
        tracer: QueryTracer | None = None,
        online_review: OnlineSamplingService | None = None,
    ) -> None:
        self._answers = answers
        self._audit = audit
        self._model_name = model_name
        self._model_version = model_version
        self._dsn = dsn or dsn_from_env()
        self._limiter = rate_limiter or RateLimiter(audit=audit)
        self._meter: UsageMeter = meter or InMemoryUsageMeter()
        self._subject_indexer = subject_indexer
        self._clock = clock or (lambda: datetime.now(UTC))
        self._glossary = glossary or Glossary(entries=())
        self._retrieval_settings = retrieval_settings
        self._retain_raw_questions = retain_raw_questions
        self._privacy_settings = privacy_settings
        self._content_safety = content_safety
        self._curated_qa = curated_qa
        self._ai_compliance = ai_compliance
        self._human_intervention = human_intervention
        self._tracer = tracer
        self._online_review = online_review

    async def _resolve_content_rules(self, tenant_id: str) -> tuple[ContentRule, ...]:
        if self._content_safety is None:
            return ()
        return await self._content_safety.rules_for(tenant_id)

    async def _resolve_generation_params(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        lang: str | None = None,
    ) -> GenerationParams | None:
        params: GenerationParams | None = None
        if self._retrieval_settings is not None:
            cohort_key = ctx.principal.id if ctx.principal is not None else None
            params = await self._retrieval_settings.generation_params_for(
                tenant_id, cohort_key=cohort_key
            )
        if lang in {"zh", "en"}:
            return (
                replace(params, language=lang)
                if params is not None
                else GenerationParams(language=lang)
            )
        return params

    async def _retain_enabled(self, tenant_id: str) -> bool:
        if self._privacy_settings is not None:
            return await self._privacy_settings.retain_raw_questions(
                tenant_id, default=self._retain_raw_questions
            )
        return self._retain_raw_questions

    def _start_trace(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        query_id: str,
        channel: str,
    ) -> QueryTrace | None:
        if self._tracer is None:
            return None
        return self._tracer.start(
            tenant_id=tenant_id,
            query_id=query_id,
            channel=channel,
            principal_id=ctx.principal.id if ctx.principal else None,
            actor_id=ctx.actor.id if ctx.actor else None,
        )

    async def _finish_trace(
        self,
        trace: QueryTrace | None,
        answer: Answer,
        *,
        source: str,
        evidence_count: int = 0,
    ) -> None:
        if trace is None or self._tracer is None:
            return
        await self._tracer.finish(
            trace,
            outcome="refused" if answer.refused else "answered",
            refusal_reason=answer.refusal_reason,
            source=source,
            citation_count=len(answer.citations),
            evidence_count=evidence_count,
        )

    async def _disabled_qa(self, tenant_id: str, question: str) -> str | None:
        if self._human_intervention is None:
            return None
        matched = await self._human_intervention.match_disabled_qa(tenant_id, question)
        return None if matched is None else matched.keyword

    async def _record_disabled_qa(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        query_id: str,
        keyword: str,
    ) -> None:
        if self._human_intervention is not None:
            principal_id = ctx.principal.id if ctx.principal else None
            await self._human_intervention.record_blocked(
                tenant_id, query_id=query_id, keyword=keyword, principal_id=principal_id
            )

    async def _forbidden_topic(self, tenant_id: str, question: str) -> str | None:
        if self._ai_compliance is None:
            return None
        return await self._ai_compliance.match_forbidden(tenant_id, question)

    async def _aigc_label_text(self, tenant_id: str) -> str | None:
        if self._ai_compliance is None:
            return None
        label = await self._ai_compliance.aigc_label_for(tenant_id)
        return label.text if label.enabled else None

    async def _record_forbidden(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        query_id: str,
        topic: str,
    ) -> None:
        if self._ai_compliance is not None:
            principal_id = ctx.principal.id if ctx.principal else None
            await self._ai_compliance.record_blocked(
                tenant_id, query_id=query_id, topic=topic, principal_id=principal_id
            )

    async def _match_curated(self, tenant_id: str, question: str) -> CuratedQaRecord | None:
        if self._curated_qa is None:
            return None
        return await self._curated_qa.match(tenant_id, question)

    async def _resolve_glossary(self, ctx: DelegationContext, tenant_id: str) -> Glossary:
        if self._retrieval_settings is None:
            return self._glossary
        cohort_key = ctx.principal.id if ctx.principal is not None else None
        return await self._retrieval_settings.glossary_for(
            tenant_id, self._glossary, cohort_key=cohort_key
        )

    async def _load_history(
        self, ctx: DelegationContext, tenant_id: str, session: str
    ) -> tuple[str, ...]:
        """FR-05-10：仅在显式开启留存时从库中加载同会话最近 10 轮提问原文。"""
        principal_id = ctx.principal.id if ctx.principal else "anonymous"
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_HISTORY_SQL, tenant_id, session, principal_id)
        finally:
            await conn.close()
        return tuple(str(row["raw_text"]) for row in reversed(rows))

    async def enforce_rate_limit(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        *,
        channel: str,
        session_id: str,
        now: datetime | None = None,
    ) -> None:
        moment = now or self._clock()
        decision = await self._limiter.check(
            ctx, tenant_id=tenant_id, channel=channel, session_id=session_id, now=moment
        )
        if not decision.allowed:
            raise RateLimited(decision)
        if decision.delay_seconds:
            await asyncio.sleep(decision.delay_seconds)

    async def ask(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        question: str,
        *,
        session_id: str | None = None,
        channel: str = "api",
        history: Sequence[str] = (),
        lang: str | None = None,
    ) -> ChatResult:
        now = self._clock()
        session = session_id or f"sess_{uuid.uuid4().hex}"
        decision = await self._limiter.check(
            ctx, tenant_id=tenant_id, channel=channel, session_id=session, now=now
        )
        if not decision.allowed:
            raise RateLimited(decision)
        if decision.delay_seconds:
            await asyncio.sleep(decision.delay_seconds)

        query_id = f"qry_{uuid.uuid4().hex}"
        answer_id = f"ans_{uuid.uuid4().hex}"
        trace = self._start_trace(ctx, tenant_id, query_id, channel)
        rewrite_started = time.monotonic()
        retain = await self._retain_enabled(tenant_id)
        if not history and retain:
            history = await self._load_history(ctx, tenant_id, session)
        understanding = understand_query(question, now=now, history=history)
        rewritten = rewrite_query(understanding.normalized, history=history)
        glossary = await self._resolve_glossary(ctx, tenant_id)
        expanded = expand_query(rewritten.rewritten, glossary)
        if trace is not None:
            trace.add_span("rewrite", (time.monotonic() - rewrite_started) * 1000)
        await self._begin_query(
            ctx,
            tenant_id,
            session,
            query_id,
            question,
            channel,
            intent_class=understanding.intent,
            lang=understanding.lang,
            raw_text=question if retain else None,
            rewritten_text=expanded.expanded if retain else None,
        )

        disabled_keyword = await self._disabled_qa(tenant_id, question)
        if disabled_keyword is not None:
            answer = Answer(
                text="该类问题已被紧急停用，无法回答。",
                sentences=(),
                citations=(),
                refused=True,
                refusal_reason="qa_disabled",
            )
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, 0, ttft_ms=None, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                source="qa_disabled",
            )
            await self._record_disabled_qa(ctx, tenant_id, query_id, disabled_keyword)
            await self._finish_trace(trace, answer, source="qa_disabled")
            return ChatResult(
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                answer=answer,
            )

        blocked_topic = await self._forbidden_topic(tenant_id, question)
        if blocked_topic is not None:
            answer = Answer(
                text="该问题涉及禁止回答的话题，无法回答。",
                sentences=(),
                citations=(),
                refused=True,
                refusal_reason="forbidden_topic",
            )
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, 0, ttft_ms=None, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                source="forbidden_topic",
            )
            await self._record_forbidden(ctx, tenant_id, query_id, blocked_topic)
            await self._finish_trace(trace, answer, source="forbidden_topic")
            return ChatResult(
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                answer=answer,
            )

        matched = await self._match_curated(tenant_id, question)
        if matched is not None:
            rules = await self._resolve_content_rules(tenant_id)
            started = time.monotonic()
            curated_answer = _answer_from_curated(matched)
            answer, sensitive_hits = apply_content_policy(curated_answer, rules)
            label = await self._aigc_label_text(tenant_id)
            if label and not answer.refused:
                answer = replace(answer, text=answer.text + "\n" + label)
            latency_ms = int((time.monotonic() - started) * 1000)
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, latency_ms, ttft_ms=None, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                sensitive_hits=sensitive_hits,
                source="curated_qa",
            )
            await self._finish_trace(trace, answer, source="curated_qa")
            return ChatResult(
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                answer=answer,
            )

        generation = await self._resolve_generation_params(ctx, tenant_id, lang)
        started = time.monotonic()
        retrieve_started = time.monotonic()
        token = set_generation_params(generation)
        trace_token = set_current_trace(trace) if trace is not None else None
        try:
            result = await self._answers.answer_with_evidence(ctx, expanded.expanded)
        finally:
            reset_generation_params(token)
            if trace_token is not None:
                reset_current_trace(trace_token)
        if trace is not None:
            trace.add_span(
                "retrieve_generate",
                (time.monotonic() - retrieve_started) * 1000,
                {"evidence_count": len(result.evidence)},
            )
        await self._record_recall(ctx, tenant_id, session, result.evidence, now)
        latency_ms = int((time.monotonic() - started) * 1000)

        rules = await self._resolve_content_rules(tenant_id)
        answer, sensitive_hits = apply_content_policy(result.answer, rules)
        label = await self._aigc_label_text(tenant_id)
        if label and not answer.refused:
            answer = replace(answer, text=answer.text + "\n" + label)
        await self._persist_answer(
            tenant_id, query_id, answer_id, answer, latency_ms, ttft_ms=None, trace=trace
        )
        await self._index_answer(tenant_id, answer_id, answer)
        self._record_usage(ctx, tenant_id, answer)
        await self._audit_events(
            ctx,
            tenant_id,
            question,
            session,
            query_id,
            answer_id,
            answer,
            raw_retained=retain,
            sensitive_hits=sensitive_hits,
        )
        await self._finish_trace(
            trace, answer, source="retrieval", evidence_count=len(result.evidence)
        )
        return ChatResult(session_id=session, query_id=query_id, answer_id=answer_id, answer=answer)

    async def ask_stream(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        question: str,
        *,
        session_id: str | None = None,
        channel: str = "api",
        history: Sequence[str] = (),
        lang: str | None = None,
    ) -> AsyncGenerator[ChatStreamEvent, None]:
        """SSE 流：逐句输出已通过引用绑定校验的句子（FR-05-12 / FR-05-05a）。"""
        now = self._clock()
        session = session_id or f"sess_{uuid.uuid4().hex}"
        decision = await self._limiter.check(
            ctx, tenant_id=tenant_id, channel=channel, session_id=session, now=now
        )
        if not decision.allowed:
            raise RateLimited(decision)
        if decision.delay_seconds:
            await asyncio.sleep(decision.delay_seconds)

        query_id = f"qry_{uuid.uuid4().hex}"
        answer_id = f"ans_{uuid.uuid4().hex}"
        trace = self._start_trace(ctx, tenant_id, query_id, channel)
        rewrite_started = time.monotonic()
        retain = await self._retain_enabled(tenant_id)
        if not history and retain:
            history = await self._load_history(ctx, tenant_id, session)
        understanding = understand_query(question, now=now, history=history)
        rewritten = rewrite_query(understanding.normalized, history=history)
        glossary = await self._resolve_glossary(ctx, tenant_id)
        expanded = expand_query(rewritten.rewritten, glossary)
        if trace is not None:
            trace.add_span("rewrite", (time.monotonic() - rewrite_started) * 1000)
        await self._begin_query(
            ctx,
            tenant_id,
            session,
            query_id,
            question,
            channel,
            intent_class=understanding.intent,
            lang=understanding.lang,
            raw_text=question if retain else None,
            rewritten_text=expanded.expanded if retain else None,
        )

        disabled_keyword = await self._disabled_qa(tenant_id, question)
        if disabled_keyword is not None:
            answer = Answer(
                text="该类问题已被紧急停用，无法回答。",
                sentences=(),
                citations=(),
                refused=True,
                refusal_reason="qa_disabled",
            )
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, 0, ttft_ms=None, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                source="qa_disabled",
            )
            await self._record_disabled_qa(ctx, tenant_id, query_id, disabled_keyword)
            await self._finish_trace(trace, answer, source="qa_disabled")
            yield ChatStreamEvent(kind="refusal", text=answer.text)
            yield ChatStreamEvent(
                kind="done",
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                refused=True,
                citations=(),
            )
            return

        blocked_topic = await self._forbidden_topic(tenant_id, question)
        if blocked_topic is not None:
            answer = Answer(
                text="该问题涉及禁止回答的话题，无法回答。",
                sentences=(),
                citations=(),
                refused=True,
                refusal_reason="forbidden_topic",
            )
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, 0, ttft_ms=None, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                source="forbidden_topic",
            )
            await self._record_forbidden(ctx, tenant_id, query_id, blocked_topic)
            await self._finish_trace(trace, answer, source="forbidden_topic")
            yield ChatStreamEvent(kind="refusal", text=answer.text)
            yield ChatStreamEvent(
                kind="done",
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                refused=True,
                citations=(),
            )
            return

        matched = await self._match_curated(tenant_id, question)
        if matched is not None:
            rules = await self._resolve_content_rules(tenant_id)
            started = time.monotonic()
            curated_answer = _answer_from_curated(matched)
            curated_sentences: list[BoundSentence] = []
            curated_citations: list[Citation] = []
            curated_sensitive_hits: list[str] = []
            curated_refusal_text: str | None = None
            refusal_hit = False
            for bound in curated_answer.sentences:
                adjusted, sentence_refused, hits = apply_sentence_policy(bound.text, rules)
                curated_sensitive_hits.extend(hits)
                if sentence_refused:
                    refusal_hit = True
                    curated_refusal_text = adjusted
                    yield ChatStreamEvent(kind="refusal", text=adjusted)
                    break
                new_bound = BoundSentence(
                    sentence_index=bound.sentence_index,
                    text=adjusted,
                    citations=bound.citations,
                )
                curated_sentences.append(new_bound)
                curated_citations.extend(bound.citations)
                yield ChatStreamEvent(
                    kind="sentence",
                    text=adjusted,
                    sentence_index=bound.sentence_index,
                    citations=bound.citations,
                )
            if refusal_hit:
                answer = Answer(
                    text=curated_refusal_text or DEFAULT_REFUSAL,
                    sentences=(),
                    citations=(),
                    refused=True,
                    refusal_reason="sensitive_content",
                )
            else:
                answer = Answer(
                    text="".join(sentence.text for sentence in curated_sentences),
                    sentences=tuple(curated_sentences),
                    citations=tuple(curated_citations),
                    refused=False,
                    refusal_reason=None,
                )
            label = await self._aigc_label_text(tenant_id)
            if label and not answer.refused:
                answer = replace(answer, text=answer.text + "\n" + label)
                yield ChatStreamEvent(
                    kind="sentence",
                    text=label,
                    sentence_index=len(curated_sentences),
                    citations=(),
                )
            latency_ms = int((time.monotonic() - started) * 1000)
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, latency_ms, ttft_ms=None, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                sensitive_hits=tuple(dict.fromkeys(curated_sensitive_hits)),
                source="curated_qa",
            )
            await self._finish_trace(trace, answer, source="curated_qa")
            yield ChatStreamEvent(
                kind="done",
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                refused=answer.refused,
                citations=answer.citations,
            )
            return

        generation = await self._resolve_generation_params(ctx, tenant_id, lang)
        rules = await self._resolve_content_rules(tenant_id)
        token = set_generation_params(generation)
        trace_token = set_current_trace(trace) if trace is not None else None
        try:
            retrieve_started = time.monotonic()
            prepared = await self._answers.prepare_stream(ctx, expanded.expanded)
            if trace is not None:
                trace.add_span(
                    "retrieve_generate",
                    (time.monotonic() - retrieve_started) * 1000,
                    {"evidence_count": len(prepared.evidence)},
                )
            signal = await self._record_recall(ctx, tenant_id, session, prepared.evidence, now)
            if signal.alert and self._limiter.config.slowdown_seconds:
                await asyncio.sleep(self._limiter.config.slowdown_seconds)

            started = time.monotonic()
            ttft_ms: int | None = None
            sentences: list[BoundSentence] = []
            citations: list[Citation] = []
            refusal_text: str | None = None
            refusal_hit = False
            sensitive_hits: list[str] = []

            try:
                async for event in prepared.events:
                    if event.kind == "sentence":
                        adjusted, sentence_refused, hits = apply_sentence_policy(event.text, rules)
                        sensitive_hits.extend(hits)
                        if sentence_refused:
                            refusal_hit = True
                            refusal_text = adjusted
                            yield ChatStreamEvent(kind="refusal", text=adjusted)
                            break
                        if ttft_ms is None:
                            ttft_ms = int((time.monotonic() - started) * 1000)
                        bound = BoundSentence(
                            sentence_index=event.sentence_index or 0,
                            text=adjusted,
                            citations=event.citations,
                        )
                        sentences.append(bound)
                        citations.extend(event.citations)
                        yield ChatStreamEvent(
                            kind="sentence",
                            text=adjusted,
                            sentence_index=event.sentence_index,
                            citations=event.citations,
                        )
                    else:
                        refusal_text = event.text
                        yield ChatStreamEvent(kind="refusal", text=event.text)
            except Exception as exc:  # noqa: BLE001
                yield ChatStreamEvent(kind="error", error=str(exc) or "generation_failed")
                return

            if refusal_hit:
                answer = Answer(
                    text=refusal_text or DEFAULT_REFUSAL,
                    sentences=(),
                    citations=(),
                    refused=True,
                    refusal_reason="sensitive_content",
                )
            else:
                answer = _assemble_stream_answer(
                    prepared_evidence=bool(prepared.evidence),
                    sentences=sentences,
                    citations=citations,
                    refusal_text=refusal_text,
                )
            label = await self._aigc_label_text(tenant_id)
            if label and not answer.refused:
                answer = replace(answer, text=answer.text + "\n" + label)
                yield ChatStreamEvent(
                    kind="sentence",
                    text=label,
                    sentence_index=len(sentences),
                    citations=(),
                )
            latency_ms = int((time.monotonic() - started) * 1000)
            await self._persist_answer(
                tenant_id, query_id, answer_id, answer, latency_ms, ttft_ms=ttft_ms, trace=trace
            )
            await self._index_answer(tenant_id, answer_id, answer)
            self._record_usage(ctx, tenant_id, answer)
            await self._audit_events(
                ctx,
                tenant_id,
                question,
                session,
                query_id,
                answer_id,
                answer,
                raw_retained=retain,
                sensitive_hits=tuple(dict.fromkeys(sensitive_hits)),
            )
            await self._finish_trace(
                trace, answer, source="retrieval", evidence_count=len(prepared.evidence)
            )
            yield ChatStreamEvent(
                kind="done",
                session_id=session,
                query_id=query_id,
                answer_id=answer_id,
                refused=answer.refused,
                citations=answer.citations,
            )
        finally:
            reset_generation_params(token)
            if trace_token is not None:
                reset_current_trace(trace_token)

    async def _index_answer(self, tenant_id: str, answer_id: str, answer: Answer) -> None:
        if self._subject_indexer is None:
            return
        await self._subject_indexer.index_location(tenant_id, "answer", answer_id, answer.text)

    async def _begin_query(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        session: str,
        query_id: str,
        question: str,
        channel: str,
        *,
        intent_class: str | None = None,
        lang: str | None = None,
        raw_text: str | None = None,
        rewritten_text: str | None = None,
    ) -> None:
        principal_id = ctx.principal.id if ctx.principal else "anonymous"
        actor_id = ctx.actor.id if ctx.actor else None
        text_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()

        conn = await asyncpg.connect(self._dsn)
        try:
            async with conn.transaction():
                await conn.execute(_SESSION_SQL, session, tenant_id, principal_id, channel)
                await conn.execute(
                    _QUERY_SQL,
                    query_id,
                    tenant_id,
                    session,
                    principal_id,
                    actor_id,
                    ctx.assurance_level,
                    channel,
                    text_hash,
                    len(question),
                    lang,
                    intent_class,
                    raw_text,
                    rewritten_text,
                )
        finally:
            await conn.close()

    async def _record_recall(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        session: str,
        evidence: Sequence[RetrievedChunk],
        now: datetime,
    ) -> ExtractionSignal:
        chunks = [(item.record.chunk_id, item.record.doc_id) for item in evidence]
        return await self._limiter.record_recall(
            ctx, tenant_id=tenant_id, session_id=session, chunks=chunks, now=now
        )

    async def _persist_answer(
        self,
        tenant_id: str,
        query_id: str,
        answer_id: str,
        answer: Answer,
        latency_ms: int,
        *,
        ttft_ms: int | None,
        trace: QueryTrace | None = None,
    ) -> None:
        persist_started = time.monotonic()
        conn = await asyncpg.connect(self._dsn)
        try:
            async with conn.transaction():
                await conn.execute(
                    _ANSWER_SQL,
                    answer_id,
                    tenant_id,
                    query_id,
                    answer.text,
                    answer.refused,
                    answer.refusal_reason,
                    self._model_name,
                    self._model_version,
                    latency_ms,
                    ttft_ms,
                )
                for citation in answer.citations:
                    await conn.execute(
                        _CITATION_SQL,
                        f"cit_{uuid.uuid4().hex}",
                        tenant_id,
                        answer_id,
                        citation.sentence_index,
                        citation.chunk_id or None,
                        citation.doc_id or None,
                        citation.page_no,
                        citation.section_path,
                        citation.clause_no,
                        citation.char_start,
                        citation.char_end,
                        citation.chunk_content_hash,
                        citation.chunk_version,
                        citation.doc_version,
                    )
        finally:
            await conn.close()
        if trace is not None:
            trace.add_span("persist", (time.monotonic() - persist_started) * 1000)
        if self._online_review is not None:
            with suppress(Exception):
                await self._online_review.maybe_sample(tenant_id, query_id, answer_id)

    def _record_usage(self, ctx: DelegationContext, tenant_id: str, answer: Answer) -> None:
        self._meter.record(
            usage_record(
                tenant_id=tenant_id,
                principal_id=ctx.principal.id if ctx.principal else None,
                actor_id=ctx.actor.id if ctx.actor else None,
                answer_text=answer.text,
            )
        )

    async def _audit_events(
        self,
        ctx: DelegationContext,
        tenant_id: str,
        question: str,
        session_id: str,
        query_id: str,
        answer_id: str,
        answer: Answer,
        *,
        raw_retained: bool = False,
        sensitive_hits: Sequence[str] = (),
        source: str = "retrieval",
    ) -> None:
        if self._audit is None:
            return
        delegation = (ctx.actor.id,) if ctx.actor else ()
        await self._audit.append(
            AuditEvent(
                category="query",
                action="ask",
                tenant_id=tenant_id,
                principal_id=ctx.principal.id if ctx.principal else None,
                actor_id=ctx.actor.id if ctx.actor else None,
                delegation_chain=delegation,
                assurance_level=ctx.assurance_level,
                target_type="session",
                target_id=session_id,
                payload={
                    "query_id": query_id,
                    "text_hash": hashlib.sha256(question.encode("utf-8")).hexdigest(),
                    "text_length": len(question),
                    "raw_retained": raw_retained,
                },
            ),
            now=datetime.now(UTC),
        )
        await self._audit.append(
            AuditEvent(
                category="answer",
                action="refused" if answer.refused else "answered",
                tenant_id=tenant_id,
                principal_id=ctx.principal.id if ctx.principal else None,
                actor_id=ctx.actor.id if ctx.actor else None,
                delegation_chain=delegation,
                assurance_level=ctx.assurance_level,
                target_type="answer",
                target_id=answer_id,
                payload={
                    "query_id": query_id,
                    "refused": answer.refused,
                    "citation_count": len(answer.citations),
                    "sensitive_hits": list(sensitive_hits),
                    "source": source,
                },
            ),
            now=datetime.now(UTC),
        )


def _answer_from_curated(record: CuratedQaRecord) -> Answer:
    """把精选问答记录转为可复用的答案与引用快照。"""
    by_sentence: dict[int, list[Citation]] = {}
    all_citations: list[Citation] = []
    for raw in record.citations:
        if not isinstance(raw, Mapping):
            continue
        sentence_index = _opt_int(raw.get("sentence_index"))
        index = 0 if sentence_index is None else sentence_index
        citation = Citation(
            sentence_index=index,
            chunk_id=str(raw.get("chunk_id") or ""),
            doc_id=str(raw.get("doc_id") or ""),
            page_no=_opt_int(raw.get("page_no")),
            section_path=_opt_str(raw.get("section_path")),
            clause_no=_opt_str(raw.get("clause_no")),
            char_start=_opt_int(raw.get("char_start")),
            char_end=_opt_int(raw.get("char_end")),
            chunk_content_hash=str(raw.get("chunk_content_hash") or ""),
            chunk_version=str(raw.get("chunk_version") or ""),
            doc_version=str(raw.get("doc_version") or ""),
        )
        by_sentence.setdefault(index, []).append(citation)
        all_citations.append(citation)
    texts = split_sentences(record.answer_text) or [record.answer_text]
    bounds = tuple(
        BoundSentence(
            sentence_index=index,
            text=text,
            citations=tuple(by_sentence.get(index, ())),
        )
        for index, text in enumerate(texts)
    )
    return Answer(
        text=record.answer_text,
        sentences=bounds,
        citations=tuple(all_citations),
        refused=False,
        refusal_reason=None,
    )


def _opt_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _opt_str(value: object) -> str | None:
    return None if value is None else str(value)


def _assemble_stream_answer(
    *,
    prepared_evidence: bool,
    sentences: list[BoundSentence],
    citations: list[Citation],
    refusal_text: str | None,
) -> Answer:
    if sentences:
        return Answer(
            text="".join(sentence.text for sentence in sentences),
            sentences=tuple(sentences),
            citations=tuple(citations),
            refused=False,
            refusal_reason=None,
        )
    return Answer(
        text=refusal_text or DEFAULT_REFUSAL,
        sentences=(),
        citations=(),
        refused=True,
        refusal_reason="no_grounded_sentence" if prepared_evidence else "no_evidence",
    )


__all__ = [
    "ChatResult",
    "ChatService",
    "ChatStreamEvent",
    "retain_raw_questions_from_env",
]
