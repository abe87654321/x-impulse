# TDD 证据：FR-10 评测与质量运营

- 测试命令：`.venv/bin/pytest tests/governance/test_evaluation_ops.py tests/api/test_admin_eval.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/governance/test_evaluation_ops_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-10 评测集/自动评测/回归对比/反馈转评测集测试（RED）` | 收集失败：`kb.api.admin_eval` 不存在 |
| GREEN | 本次 feat 提交 | 评测单元/API 11 条 + 集成 1 条通过；全量单测 `453 passed, 2 skipped`；集成 `51 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 评测集/用例创建时强制 PII 脱敏并保留 expected_chunk_ids | `test_eval_cases_redact_pii_and_keep_expected_evidence` |
| 2 | 自动评测输出命中率/引用正确率/幻觉率/拒答率与分场景报表 | `test_eval_run_metrics_and_bad_case_attribution` |
| 3 | 坏例归因区分 knowledge_missing / generation_failure | 同上 |
| 4 | 回归对比检测指标回退并输出 deltas | `test_eval_regression_compare_detects_decay` |
| 5 | 点踩反馈转评测集：原文未留存拒绝，入集前脱敏 | `test_case_from_feedback_requires_retained_question_and_redacts` |
| 6 | 管理面 API CRUD/运行/对比/鉴权与 agent 写禁止 | `tests/api/test_admin_eval.py` |
| 7 | Postgres 持久化 eval_runs 与版本快照 | `test_eval_postgres_flow` |
| 8 | 统一管理面入口路由 `/admin/eval` | `tests/api/test_admin_app.py` |

## 已知范围

- 评测执行器通过 `EvaluationService(runner=...)` / `build_admin_app_from_env(eval_runner=...)` 注入；
  API 本身不构造检索/生成链路。
- `eval_runs` 不落问题/答案原文，只存结构化指标与失败阶段。
