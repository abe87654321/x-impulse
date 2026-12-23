"""评测与质量运营 —— FR-10。

- FR-10-01 评测集管理：问题 / 标准答案 / 期望证据三元组，入集前强制 PII 脱敏；
- FR-10-02 自动评测：一键跑批，输出命中率、引用正确率、幻觉率、拒答率；
- FR-10-03 回归对比：对比两次运行的指标，检测指标回退；
- FR-10-05 分场景报表：按 scenario 汇总；
- FR-10-06 坏例归因：召回失败 / 生成失败 / 知识缺失；
- FR-10-07 从点踩反馈生成评测集（问题原文未留存时拒绝，不凭空编造）；
- FR-10-08 版本管理：评测集带 version，评测运行记录快照 set_version。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import asyncpg

from kb.compliance.pii import detect_pii_spans
from kb.database import dsn_from_env

_PII_LABELS = {
    "email": "EMAIL",
    "id_card_cn": "ID_CARD",
    "phone_cn": "PHONE",
    "bank_card": "BANK_CARD",
}
_METRIC_KEYS = (
    "hit_rate",
    "citation_correct_rate",
    "hallucination_rate",
    "refusal_rate",
)


class EvaluationError(ValueError):
    """评测请求非法。"""


class EvaluationNotFound(LookupError):
    """评测集 / 评测运行 / 反馈不存在。"""


@dataclass(frozen=True)
class EvalSetRecord:
    set_id: str
    tenant_id: str
    name: str
    version: str
    created_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "set_id": self.set_id,
            "tenant_id": self.tenant_id,
            "name": self.name,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class EvalCaseRecord:
    case_id: str
    tenant_id: str
    set_id: str
    question: str
    expected_answer: str | None
    expected_chunk_ids: tuple[str, ...]
    scenario: str | None
    pii_redacted: bool
    created_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "case_id": self.case_id,
            "tenant_id": self.tenant_id,
            "set_id": self.set_id,
            "question": self.question,
            "expected_answer": self.expected_answer,
            "expected_chunk_ids": list(self.expected_chunk_ids),
            "scenario": self.scenario,
            "pii_redacted": self.pii_redacted,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class EvaluationAnswer:
    answer_text: str
    refused: bool
    retrieved_chunk_ids: tuple[str, ...]
    cited_chunk_ids: tuple[str, ...]


class EvaluationRunner(Protocol):
    async def run_case(self, ctx: object, question: str) -> EvaluationAnswer: ...


@dataclass(frozen=True)
class EvalRunRecord:
    run_id: str
    tenant_id: str
    set_id: str
    set_version: str
    label: str
    params: dict[str, object]
    metrics: dict[str, object]
    results: tuple[dict[str, object], ...]
    created_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "set_id": self.set_id,
            "set_version": self.set_version,
            "label": self.label,
            "params": dict(self.params),
            "metrics": dict(self.metrics),
            "results": [dict(item) for item in self.results],
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class RegressionReport:
    baseline_run_id: str
    candidate_run_id: str
    deltas: dict[str, float]
    regressions: tuple[str, ...]
    regressed: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "baseline_run_id": self.baseline_run_id,
            "candidate_run_id": self.candidate_run_id,
            "deltas": dict(self.deltas),
            "regressions": list(self.regressions),
            "regressed": self.regressed,
        }


class EvaluationRepository(Protocol):
    async def create_set(self, record: EvalSetRecord) -> EvalSetRecord: ...

    async def list_sets(self, tenant_id: str) -> list[EvalSetRecord]: ...

    async def get_set(self, tenant_id: str, set_id: str) -> EvalSetRecord | None: ...

    async def create_case(self, record: EvalCaseRecord) -> EvalCaseRecord: ...

    async def list_cases(self, tenant_id: str, set_id: str) -> list[EvalCaseRecord]: ...

    async def save_run(self, record: EvalRunRecord) -> EvalRunRecord: ...

    async def get_run(self, tenant_id: str, run_id: str) -> EvalRunRecord | None: ...

    async def feedback_context(
        self, tenant_id: str, feedback_id: str
    ) -> tuple[str | None, str] | None: ...


class InMemoryEvaluationRepository:
    def __init__(self) -> None:
        self._sets: dict[tuple[str, str], EvalSetRecord] = {}
        self._cases: dict[tuple[str, str], EvalCaseRecord] = {}
        self._runs: dict[tuple[str, str], EvalRunRecord] = {}
        self._feedback: dict[tuple[str, str], tuple[str | None, str]] = {}

    def add_feedback_context(
        self,
        tenant_id: str,
        feedback_id: str,
        *,
        question_raw: str | None,
        answer_text: str,
    ) -> None:
        self._feedback[(tenant_id, feedback_id)] = (question_raw, answer_text)

    async def create_set(self, record: EvalSetRecord) -> EvalSetRecord:
        self._sets[(record.tenant_id, record.set_id)] = record
        return record

    async def list_sets(self, tenant_id: str) -> list[EvalSetRecord]:
        items = [item for item in self._sets.values() if item.tenant_id == tenant_id]
        items.sort(key=lambda item: (item.created_at, item.set_id), reverse=True)
        return items

    async def get_set(self, tenant_id: str, set_id: str) -> EvalSetRecord | None:
        return self._sets.get((tenant_id, set_id))

    async def create_case(self, record: EvalCaseRecord) -> EvalCaseRecord:
        self._cases[(record.tenant_id, record.case_id)] = record
        return record

    async def list_cases(self, tenant_id: str, set_id: str) -> list[EvalCaseRecord]:
        items = [
            item
            for item in self._cases.values()
            if item.tenant_id == tenant_id and item.set_id == set_id
        ]
        items.sort(key=lambda item: item.case_id)
        return items

    async def save_run(self, record: EvalRunRecord) -> EvalRunRecord:
        self._runs[(record.tenant_id, record.run_id)] = record
        return record

    async def get_run(self, tenant_id: str, run_id: str) -> EvalRunRecord | None:
        return self._runs.get((tenant_id, run_id))

    async def feedback_context(
        self, tenant_id: str, feedback_id: str
    ) -> tuple[str | None, str] | None:
        return self._feedback.get((tenant_id, feedback_id))


_SET_COLUMNS = "set_id, tenant_id, name, version, created_at"
_CASE_COLUMNS = """
case_id, tenant_id, set_id, question, expected_answer, expected_chunk_ids,
scenario, pii_redacted, created_at
"""
_RUN_COLUMNS = """
run_id, tenant_id, set_id, set_version, label, params, metrics, results, created_at
"""

_INSERT_SET_SQL = f"""
INSERT INTO eval_sets (set_id, tenant_id, name, version, created_at)
VALUES ($1, $2, $3, $4, $5)
RETURNING {_SET_COLUMNS}
"""  # noqa: S608
_LIST_SETS_SQL = f"""
SELECT {_SET_COLUMNS} FROM eval_sets
WHERE tenant_id = $1 ORDER BY created_at DESC, set_id DESC
"""  # noqa: S608
_GET_SET_SQL = f"""
SELECT {_SET_COLUMNS} FROM eval_sets WHERE tenant_id = $1 AND set_id = $2
"""  # noqa: S608
_INSERT_CASE_SQL = f"""
INSERT INTO eval_cases
    (case_id, tenant_id, set_id, question, expected_answer, expected_chunk_ids,
     scenario, pii_redacted, created_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
RETURNING {_CASE_COLUMNS}
"""  # noqa: S608
_LIST_CASES_SQL = f"""
SELECT {_CASE_COLUMNS} FROM eval_cases
WHERE tenant_id = $1 AND set_id = $2 ORDER BY case_id
"""  # noqa: S608
_INSERT_RUN_SQL = f"""
INSERT INTO eval_runs
    (run_id, tenant_id, set_id, set_version, label, params, metrics, results, created_at)
VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8::jsonb, $9)
RETURNING {_RUN_COLUMNS}
"""  # noqa: S608
_GET_RUN_SQL = f"""
SELECT {_RUN_COLUMNS} FROM eval_runs WHERE tenant_id = $1 AND run_id = $2
"""  # noqa: S608
_FEEDBACK_CONTEXT_SQL = """
SELECT q.raw_text, a.text
FROM feedback f
JOIN answers a ON a.tenant_id = f.tenant_id AND a.answer_id = f.answer_id
JOIN queries q ON q.tenant_id = a.tenant_id AND q.query_id = a.query_id
WHERE f.tenant_id = $1 AND f.feedback_id = $2
"""


class PostgresEvaluationRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn or dsn_from_env()

    async def create_set(self, record: EvalSetRecord) -> EvalSetRecord:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_SET_SQL,
                record.set_id,
                record.tenant_id,
                record.name,
                record.version,
                record.created_at,
            )
        finally:
            await conn.close()
        return _to_set(row)

    async def list_sets(self, tenant_id: str) -> list[EvalSetRecord]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_SETS_SQL, tenant_id)
        finally:
            await conn.close()
        return [_to_set(row) for row in rows]

    async def get_set(self, tenant_id: str, set_id: str) -> EvalSetRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_SET_SQL, tenant_id, set_id)
        finally:
            await conn.close()
        return None if row is None else _to_set(row)

    async def create_case(self, record: EvalCaseRecord) -> EvalCaseRecord:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_CASE_SQL,
                record.case_id,
                record.tenant_id,
                record.set_id,
                record.question,
                record.expected_answer,
                list(record.expected_chunk_ids),
                record.scenario,
                record.pii_redacted,
                record.created_at,
            )
        finally:
            await conn.close()
        return _to_case(row)

    async def list_cases(self, tenant_id: str, set_id: str) -> list[EvalCaseRecord]:
        conn = await asyncpg.connect(self._dsn)
        try:
            rows = await conn.fetch(_LIST_CASES_SQL, tenant_id, set_id)
        finally:
            await conn.close()
        return [_to_case(row) for row in rows]

    async def save_run(self, record: EvalRunRecord) -> EvalRunRecord:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                _INSERT_RUN_SQL,
                record.run_id,
                record.tenant_id,
                record.set_id,
                record.set_version,
                record.label,
                json.dumps(record.params, ensure_ascii=False),
                json.dumps(record.metrics, ensure_ascii=False),
                json.dumps(list(record.results), ensure_ascii=False),
                record.created_at,
            )
        finally:
            await conn.close()
        return _to_run(row)

    async def get_run(self, tenant_id: str, run_id: str) -> EvalRunRecord | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_GET_RUN_SQL, tenant_id, run_id)
        finally:
            await conn.close()
        return None if row is None else _to_run(row)

    async def feedback_context(
        self, tenant_id: str, feedback_id: str
    ) -> tuple[str | None, str] | None:
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_FEEDBACK_CONTEXT_SQL, tenant_id, feedback_id)
        finally:
            await conn.close()
        if row is None:
            return None
        return (
            None if row["raw_text"] is None else str(row["raw_text"]),
            str(row["text"]),
        )


def _decode_json(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value


def _to_set(row: asyncpg.Record) -> EvalSetRecord:
    return EvalSetRecord(
        set_id=str(row["set_id"]),
        tenant_id=str(row["tenant_id"]),
        name=str(row["name"]),
        version=str(row["version"]),
        created_at=row["created_at"],
    )


def _to_case(row: asyncpg.Record) -> EvalCaseRecord:
    return EvalCaseRecord(
        case_id=str(row["case_id"]),
        tenant_id=str(row["tenant_id"]),
        set_id=str(row["set_id"]),
        question=str(row["question"]),
        expected_answer=None if row["expected_answer"] is None else str(row["expected_answer"]),
        expected_chunk_ids=tuple(str(cid) for cid in (row["expected_chunk_ids"] or ())),
        scenario=None if row["scenario"] is None else str(row["scenario"]),
        pii_redacted=bool(row["pii_redacted"]),
        created_at=row["created_at"],
    )


def _to_run(row: asyncpg.Record) -> EvalRunRecord:
    results_raw = _decode_json(row["results"]) or []
    params_raw = _decode_json(row["params"]) or {}
    metrics_raw = _decode_json(row["metrics"]) or {}
    results = [
        dict(item)
        for item in (results_raw if isinstance(results_raw, list) else [])
        if isinstance(item, Mapping)
    ]
    params = dict(params_raw) if isinstance(params_raw, Mapping) else {}
    metrics = dict(metrics_raw) if isinstance(metrics_raw, Mapping) else {}
    return EvalRunRecord(
        run_id=str(row["run_id"]),
        tenant_id=str(row["tenant_id"]),
        set_id=str(row["set_id"]),
        set_version=str(row["set_version"]),
        label=str(row["label"]),
        params=params,
        metrics=metrics,
        results=tuple(results),
        created_at=row["created_at"],
    )


def redact_for_eval(text: str) -> str:
    """FR-10-07：入集前对可识别 PII 做脱敏替换。"""
    spans = detect_pii_spans(text)
    redacted = text
    for start, end, detected in reversed(spans):
        label = _PII_LABELS.get(detected.subject_type, "PII")
        redacted = redacted[:start] + f"[{label}]" + redacted[end:]
    return redacted


def _outcome(
    case: EvalCaseRecord, answer: EvaluationAnswer
) -> dict[str, object]:
    expected = set(case.expected_chunk_ids)
    retrieved = set(answer.retrieved_chunk_ids)
    cited = set(answer.cited_chunk_ids)
    if expected:
        hit = bool(expected & retrieved)
        citation_correct = bool(cited) and expected.issubset(cited)
    else:
        hit = not answer.refused
        citation_correct = bool(cited) if cited else not answer.refused
    hallucination = (not answer.refused) and (
        not cited or (bool(expected) and not expected.intersection(cited))
    )
    if expected and not hit:
        failure_stage = "knowledge_missing" if not retrieved else "retrieval_failure"
    elif answer.refused or hallucination:
        failure_stage = "generation_failure"
    else:
        failure_stage = None
    return {
        "case_id": case.case_id,
        "question": case.question,
        "scenario": case.scenario,
        "refused": answer.refused,
        "hit": hit,
        "citation_correct": citation_correct,
        "hallucination": hallucination,
        "failure_stage": failure_stage,
    }


def _metrics(outcomes: Sequence[Mapping[str, object]]) -> dict[str, object]:
    count = len(outcomes)
    if count == 0:
        return {
            "case_count": 0,
            "hit_rate": 0.0,
            "citation_correct_rate": 0.0,
            "hallucination_rate": 0.0,
            "refusal_rate": 0.0,
            "failed_stages": {},
        }
    stages: dict[str, int] = {}
    for item in outcomes:
        stage = item.get("failure_stage")
        if isinstance(stage, str):
            stages[stage] = stages.get(stage, 0) + 1
    return {
        "case_count": count,
        "hit_rate": round(sum(1 for x in outcomes if x["hit"]) / count, 6),
        "citation_correct_rate": round(
            sum(1 for x in outcomes if x["citation_correct"]) / count, 6
        ),
        "hallucination_rate": round(
            sum(1 for x in outcomes if x["hallucination"]) / count, 6
        ),
        "refusal_rate": round(sum(1 for x in outcomes if x["refused"]) / count, 6),
        "failed_stages": stages,
    }


class EvaluationService:
    def __init__(
        self,
        repository: EvaluationRepository,
        *,
        runner: EvaluationRunner | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._runner = runner
        self._clock = clock or (lambda: datetime.now(UTC))

    async def create_set(self, tenant_id: str, *, name: str, version: str) -> EvalSetRecord:
        clean_name = _require_text(name, "name")
        clean_version = _require_text(version, "version")
        record = EvalSetRecord(
            set_id=f"evs_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            name=clean_name,
            version=clean_version,
            created_at=self._clock(),
        )
        return await self._repo.create_set(record)

    async def list_sets(self, tenant_id: str) -> list[EvalSetRecord]:
        return await self._repo.list_sets(tenant_id)

    async def get_set(self, tenant_id: str, set_id: str) -> EvalSetRecord:
        record = await self._repo.get_set(tenant_id, set_id)
        if record is None:
            raise EvaluationNotFound(set_id)
        return record

    async def list_cases(self, tenant_id: str, set_id: str) -> list[EvalCaseRecord]:
        await self.get_set(tenant_id, set_id)
        return await self._repo.list_cases(tenant_id, set_id)

    async def add_case(
        self,
        tenant_id: str,
        set_id: str,
        question: str,
        *,
        expected_answer: str | None = None,
        expected_chunk_ids: Sequence[str] = (),
        scenario: str | None = None,
    ) -> EvalCaseRecord:
        await self.get_set(tenant_id, set_id)
        clean_question = redact_for_eval(_require_text(question, "question"))
        clean_answer = (
            None if expected_answer is None else redact_for_eval(expected_answer)
        )
        if scenario is not None and not isinstance(scenario, str):
            raise EvaluationError("scenario 必须是字符串")
        chunks = tuple(str(cid) for cid in expected_chunk_ids)
        record = EvalCaseRecord(
            case_id=f"evc_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            set_id=set_id,
            question=clean_question,
            expected_answer=clean_answer,
            expected_chunk_ids=chunks,
            scenario=scenario.strip() if isinstance(scenario, str) and scenario.strip() else None,
            pii_redacted=True,
            created_at=self._clock(),
        )
        return await self._repo.create_case(record)

    async def add_case_from_feedback(
        self,
        tenant_id: str,
        set_id: str,
        feedback_id: str,
        *,
        expected_chunk_ids: Sequence[str] = (),
        scenario: str | None = None,
    ) -> EvalCaseRecord:
        await self.get_set(tenant_id, set_id)
        context = await self._repo.feedback_context(tenant_id, feedback_id)
        if context is None:
            raise EvaluationNotFound(feedback_id)
        question_raw, answer_text = context
        if question_raw is None or not question_raw.strip():
            raise EvaluationError("提问原文未留存，无法从该反馈生成评测集")
        return await self.add_case(
            tenant_id,
            set_id,
            question_raw,
            expected_answer=answer_text,
            expected_chunk_ids=expected_chunk_ids,
            scenario=scenario,
        )

    async def run(
        self,
        tenant_id: str,
        set_id: str,
        *,
        ctx: object,
        label: str = "",
        params: Mapping[str, object] | None = None,
    ) -> EvalRunRecord:
        eval_set = await self.get_set(tenant_id, set_id)
        if self._runner is None:
            raise EvaluationError("未配置评测执行器")
        cases = await self._repo.list_cases(tenant_id, set_id)
        if not cases:
            raise EvaluationError("评测集没有用例")
        outcomes: list[dict[str, object]] = []
        for case in cases:
            answer = await self._runner.run_case(ctx, case.question)
            outcomes.append(_outcome(case, answer))
        metrics = _metrics(outcomes)
        metrics["by_scenario"] = _by_scenario(outcomes)
        record = EvalRunRecord(
            run_id=f"evr_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            set_id=set_id,
            set_version=eval_set.version,
            label=label if isinstance(label, str) else "",
            params=dict(params or {}),
            metrics=metrics,
            results=tuple(outcomes),
            created_at=self._clock(),
        )
        return await self._repo.save_run(record)

    async def get_run(self, tenant_id: str, run_id: str) -> EvalRunRecord:
        record = await self._repo.get_run(tenant_id, run_id)
        if record is None:
            raise EvaluationNotFound(run_id)
        return record

    async def compare(
        self,
        tenant_id: str,
        baseline_run_id: str,
        candidate_run_id: str,
        *,
        max_drop: float = 0.02,
    ) -> RegressionReport:
        baseline = await self.get_run(tenant_id, baseline_run_id)
        candidate = await self.get_run(tenant_id, candidate_run_id)
        deltas: dict[str, float] = {}
        regressions: list[str] = []
        for key in _METRIC_KEYS:
            before = float(str(baseline.metrics.get(key, 0.0) or 0.0))
            after = float(str(candidate.metrics.get(key, 0.0) or 0.0))
            delta = round(after - before, 6)
            deltas[key] = delta
            if key in {"hit_rate", "citation_correct_rate"} and delta < -max_drop:
                regressions.append(key)
            if key in {"hallucination_rate", "refusal_rate"} and delta > max_drop:
                regressions.append(key)
        return RegressionReport(
            baseline_run_id=baseline.run_id,
            candidate_run_id=candidate.run_id,
            deltas=deltas,
            regressions=tuple(regressions),
            regressed=bool(regressions),
        )


def _by_scenario(outcomes: Sequence[Mapping[str, object]]) -> dict[str, object]:
    grouped: dict[str, list[Mapping[str, object]]] = {}
    for item in outcomes:
        scenario = item.get("scenario")
        key = scenario if isinstance(scenario, str) and scenario else "unspecified"
        grouped.setdefault(key, []).append(item)
    return {key: _metrics(items) for key, items in sorted(grouped.items())}


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvaluationError(f"{name} 不能为空")
    return value.strip()


__all__ = [
    "EvalCaseRecord",
    "EvalRunRecord",
    "EvalSetRecord",
    "EvaluationAnswer",
    "EvaluationError",
    "EvaluationNotFound",
    "EvaluationRepository",
    "EvaluationRunner",
    "EvaluationService",
    "InMemoryEvaluationRepository",
    "PostgresEvaluationRepository",
    "RegressionReport",
    "redact_for_eval",
]
