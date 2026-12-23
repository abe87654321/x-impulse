# TDD 证据：FR-15 可观测性（Prometheus 指标与安全告警）

- 测试命令：`.venv/bin/pytest tests/governance/test_observability.py tests/api/test_admin_observability.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/governance/test_observability_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-15 可观测性指标与安全告警测试（RED）` | 收集失败：`kb.api.admin_observability` 不存在 |
| GREEN | 本次 feat 提交 | 单元/API 10 条 + 集成 1 条通过；全量单测 `459 passed, 2 skipped`；集成 `52 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | Prometheus 文本暴露核心指标（提问/拒答率/引用覆盖率/耗时/缓存/抑制清单等） | `test_prometheus_export_contains_core_metrics` |
| 2 | 空分母与空耗时输出 0.0，不抛异常 | `test_render_prometheus_handles_none_and_rate_denominators` |
| 3 | 安全告警阈值可从 `service_settings` 读取与修改，角色鉴权生效 | `test_alerts_follow_configurable_thresholds_and_role_checks` |
| 4 | `/metrics` 支持 tenant_id/window_minutes，默认 default/60 | `test_app_metrics_endpoint_exposes_prometheus_text` |
| 5 | 管理面告警查询/阈值更新与 agent 写禁止 | `test_admin_observability_alerts_and_rules` |
| 6 | Postgres 指标 SQL 与现有表字段一致 | `test_observability_postgres_metrics` |
| 7 | 统一管理面入口路由 `/admin/observability` | `tests/api/test_admin_app.py` |

## 已知范围

- 未改动数据库结构（只读既有表）；`suppression_hits` 读取 `audit_log.action='suppression_hit'`，
  待删除/抑制链路写入该事件后指标才会增长。
