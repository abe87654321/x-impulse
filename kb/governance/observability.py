"""可观测性 —— FR-15。

- FR-15-03：以 Prometheus 文本格式暴露核心指标（提问量、拒答率、引用覆盖率、
  响应耗时 avg/p95、首字延迟、缓存条目、点踩、抑制清单、删除积压、安全告警）。
- FR-15-05：安全告警（抑制清单异常增长、安全事件聚集、删除积压），阈值
  存 `service_settings`（键 `observability.alert_rules`），改阈值不改代码。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import asyncpg

from kb.database import dsn_from_env
from kb.governance.settings_service import (
    DEFAULT_SETTINGS_WRITERS,
    SettingsWriteDenied,
)
from kb.governance.settings_store import SettingsStore

ALERT_RULES_KEY = "observability.alert_rules"
_RULE_FIELDS = (
    "suppression_growth_threshold",
    "security_alert_threshold",
    "erasure_backlog_threshold",
)


class ObservabilityError(ValueError):
    """可观测性参数非法。"""


@dataclass(frozen=True)
class OperationalMetrics:
    questions: int = 0
    answers: int = 0
    refusals: int = 0
    answers_with_citations: int = 0
    avg_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    avg_ttft_ms: float | None = None
    p95_ttft_ms: float | None = None
    cache_entries: int = 0
    downvotes: int = 0
    suppression_entries: int = 0
    erasure_pending: int = 0
    erasure_failed: int = 0
    security_alerts: int = 0
    batch_extraction_alerts: int = 0
    suppression_hits: int = 0


@dataclass(frozen=True)
class AlertRules:
    suppression_growth_threshold: int = 50
    security_alert_threshold: int = 10
    erasure_backlog_threshold: int = 20

    def to_dict(self) -> dict[str, int]:
        return {
            "suppression_growth_threshold": self.suppression_growth_threshold,
            "security_alert_threshold": self.security_alert_threshold,
            "erasure_backlog_threshold": self.erasure_backlog_threshold,
        }


class ObservabilityRepository(Protocol):
    async def collect(
        self, tenant_id: str, *, window_minutes: int
    ) -> OperationalMetrics: ...


_METRICS_SQL = """
SELECT
  (SELECT count(*) FROM queries
    WHERE tenant_id = $1 AND created_at >= $2) AS questions,
  (SELECT count(*) FROM answers
    WHERE tenant_id = $1 AND created_at >= $2) AS answers,
  (SELECT count(*) FROM answers
    WHERE tenant_id = $1 AND created_at >= $2 AND refused) AS refusals,
  (SELECT count(*) FROM answers a
    WHERE a.tenant_id = $1 AND a.created_at >= $2
      AND EXISTS (
        SELECT 1 FROM citations c
        WHERE c.tenant_id = a.tenant_id AND c.answer_id = a.answer_id
      )) AS answers_with_citations,
  (SELECT avg(latency_ms)::double precision FROM answers
    WHERE tenant_id = $1 AND created_at >= $2) AS avg_latency_ms,
  (SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::double precision
    FROM answers WHERE tenant_id = $1 AND created_at >= $2) AS p95_latency_ms,
  (SELECT avg(ttft_ms)::double precision FROM answers
    WHERE tenant_id = $1 AND created_at >= $2) AS avg_ttft_ms,
  (SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY ttft_ms)::double precision
    FROM answers WHERE tenant_id = $1 AND created_at >= $2) AS p95_ttft_ms,
  (SELECT count(*) FROM query_cache WHERE tenant_id = $1) AS cache_entries,
  (SELECT count(*) FROM feedback
    WHERE tenant_id = $1 AND rating = -1 AND created_at >= $2) AS downvotes,
  (SELECT count(*) FROM suppression_list WHERE tenant_id = $1) AS suppression_entries,
  (SELECT count(*) FROM erasure_scopes
    WHERE tenant_id = $1 AND status = 'PENDING') AS erasure_pending,
  (SELECT count(*) FROM erasure_scopes
    WHERE tenant_id = $1 AND status = 'FAILED') AS erasure_failed,
  (SELECT count(*) FROM audit_log
    WHERE tenant_id = $1 AND category = 'security' AND ts >= $2) AS security_alerts,
  (SELECT count(*) FROM audit_log
    WHERE tenant_id = $1 AND category = 'security' AND ts >= $2
      AND action = 'batch_extraction_detected') AS batch_extraction_alerts,
  (SELECT count(*) FROM audit_log
    WHERE tenant_id = $1 AND ts >= $2 AND action = 'suppression_hit') AS suppression_hits
"""


class PostgresObservabilityRepository:
    def __init__(
        self,
        dsn: str | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._dsn = dsn or dsn_from_env()
        self._clock = clock or (lambda: datetime.now(UTC))

    async def collect(
        self, tenant_id: str, *, window_minutes: int
    ) -> OperationalMetrics:
        since = self._clock() - timedelta(minutes=window_minutes)
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(_METRICS_SQL, tenant_id, since)
        finally:
            await conn.close()
        if row is None:
            return OperationalMetrics()
        return OperationalMetrics(
            questions=int(row["questions"] or 0),
            answers=int(row["answers"] or 0),
            refusals=int(row["refusals"] or 0),
            answers_with_citations=int(row["answers_with_citations"] or 0),
            avg_latency_ms=_opt_float(row["avg_latency_ms"]),
            p95_latency_ms=_opt_float(row["p95_latency_ms"]),
            avg_ttft_ms=_opt_float(row["avg_ttft_ms"]),
            p95_ttft_ms=_opt_float(row["p95_ttft_ms"]),
            cache_entries=int(row["cache_entries"] or 0),
            downvotes=int(row["downvotes"] or 0),
            suppression_entries=int(row["suppression_entries"] or 0),
            erasure_pending=int(row["erasure_pending"] or 0),
            erasure_failed=int(row["erasure_failed"] or 0),
            security_alerts=int(row["security_alerts"] or 0),
            batch_extraction_alerts=int(row["batch_extraction_alerts"] or 0),
            suppression_hits=int(row["suppression_hits"] or 0),
        )


def _opt_float(value: object) -> float | None:
    return None if value is None else float(str(value))


def render_prometheus(metrics: OperationalMetrics, *, tenant_id: str) -> str:
    label = f'{{tenant="{tenant_id}"}}'
    refusal_rate = (
        round(metrics.refusals / metrics.answers, 6) if metrics.answers else 0.0
    )
    citation_coverage = (
        round(metrics.answers_with_citations / metrics.answers, 6)
        if metrics.answers
        else 0.0
    )
    lines: list[str] = []
    for name, kind, value in (
        ("kb_questions_total", "counter", metrics.questions),
        ("kb_answers_total", "counter", metrics.answers),
        ("kb_refusals_total", "counter", metrics.refusals),
        ("kb_refusal_rate", "gauge", refusal_rate),
        ("kb_citation_coverage_ratio", "gauge", citation_coverage),
        ("kb_answer_latency_ms_avg", "gauge", metrics.avg_latency_ms or 0.0),
        ("kb_answer_latency_ms_p95", "gauge", metrics.p95_latency_ms or 0.0),
        ("kb_answer_ttft_ms_avg", "gauge", metrics.avg_ttft_ms or 0.0),
        ("kb_answer_ttft_ms_p95", "gauge", metrics.p95_ttft_ms or 0.0),
        ("kb_query_cache_entries", "gauge", metrics.cache_entries),
        ("kb_feedback_downvotes_total", "counter", metrics.downvotes),
        ("kb_suppression_list_entries", "gauge", metrics.suppression_entries),
        ("kb_suppression_hits_total", "counter", metrics.suppression_hits),
        ("kb_erasure_scopes_pending", "gauge", metrics.erasure_pending),
        ("kb_erasure_scopes_failed", "gauge", metrics.erasure_failed),
        ("kb_security_alerts_total", "counter", metrics.security_alerts),
        (
            "kb_batch_extraction_alerts_total",
            "counter",
            metrics.batch_extraction_alerts,
        ),
    ):
        lines.append(f"# TYPE {name} {kind}")
        lines.append(f"{name}{label} {value}")
    return "\n".join(lines) + "\n"


class ObservabilityService:
    def __init__(
        self,
        repository: ObservabilityRepository,
        *,
        settings: SettingsStore | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._settings = settings
        self._clock = clock or (lambda: datetime.now(UTC))

    async def rules_for(self, tenant_id: str) -> AlertRules:
        if self._settings is None:
            return AlertRules()
        stored = await self._settings.load(tenant_id)
        raw = stored.get(ALERT_RULES_KEY)
        if raw is None:
            return AlertRules()
        return _parse_rules(raw)  # type: ignore[arg-type]

    async def update_rules(
        self,
        roles: Sequence[str],
        tenant_id: str,
        updates: Mapping[str, object],
        *,
        updated_by: str,
    ) -> AlertRules:
        if not any(role in DEFAULT_SETTINGS_WRITERS for role in roles):
            raise SettingsWriteDenied("当前角色无权修改告警阈值")
        if not isinstance(updates, Mapping) or not updates:
            raise ObservabilityError("没有需要修改的告警规则")
        unknown = set(updates) - set(_RULE_FIELDS)
        if unknown:
            raise ObservabilityError(f"未知告警规则：{sorted(unknown)}")
        current = (await self.rules_for(tenant_id)).to_dict()
        merged = dict(current)
        for key, value in updates.items():
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ObservabilityError(f"{key} 必须是正整数")
            merged[key] = value
        if self._settings is None:
            raise ObservabilityError("未配置设置存储")
        await self._settings.put(tenant_id, ALERT_RULES_KEY, merged, updated_by)
        return AlertRules(**merged)

    async def alerts(
        self, tenant_id: str, *, window_minutes: int = 60
    ) -> tuple[dict[str, object], ...]:
        _validate_window(window_minutes)
        metrics = await self._repo.collect(tenant_id, window_minutes=window_minutes)
        rules = await self.rules_for(tenant_id)
        found: list[dict[str, object]] = []
        if metrics.suppression_entries > rules.suppression_growth_threshold:
            found.append(
                _alert(
                    "suppression_growth",
                    metrics.suppression_entries,
                    rules.suppression_growth_threshold,
                    "抑制清单条目异常增长，请核查是否存在删除滥用",
                )
            )
        if metrics.security_alerts > rules.security_alert_threshold:
            found.append(
                _alert(
                    "security_alerts",
                    metrics.security_alerts,
                    rules.security_alert_threshold,
                    "安全事件数量超过阈值",
                )
            )
        if metrics.erasure_pending > rules.erasure_backlog_threshold:
            found.append(
                _alert(
                    "erasure_backlog",
                    metrics.erasure_pending,
                    rules.erasure_backlog_threshold,
                    "待处理擦除任务积压超过阈值",
                )
            )
        return tuple(found)

    async def prometheus(
        self, tenant_id: str, *, window_minutes: int = 60
    ) -> str:
        _validate_window(window_minutes)
        metrics = await self._repo.collect(tenant_id, window_minutes=window_minutes)
        return render_prometheus(metrics, tenant_id=tenant_id)


def _validate_window(window_minutes: int) -> None:
    if isinstance(window_minutes, bool) or window_minutes <= 0 or window_minutes > 10080:
        raise ObservabilityError("window_minutes 必须在 1..10080 之间")


def _parse_rules(raw: object) -> AlertRules:
    if not isinstance(raw, Mapping):
        raise ObservabilityError("告警规则必须是对象")
    unknown = set(raw) - set(_RULE_FIELDS)
    if unknown:
        raise ObservabilityError(f"未知告警规则：{sorted(unknown)}")
    values: dict[str, int] = {}
    for key, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ObservabilityError(f"{key} 必须是正整数")
        values[str(key)] = value
    return AlertRules(**values)


def _alert(
    code: str, current: int, threshold: int, message: str
) -> dict[str, object]:
    return {
        "code": code,
        "severity": "high",
        "current": current,
        "threshold": threshold,
        "message": message,
    }


__all__ = [
    "ALERT_RULES_KEY",
    "AlertRules",
    "ObservabilityError",
    "ObservabilityRepository",
    "ObservabilityService",
    "OperationalMetrics",
    "PostgresObservabilityRepository",
    "render_prometheus",
]
