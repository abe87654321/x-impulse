# TDD 证据：FR-14-09 答案可解释回放

- 测试命令：`.venv/bin/pytest tests/api/test_admin_explain.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/governance/test_answer_explain_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-14-09 答案可解释回放测试（RED）` | 收集失败：`kb.governance.answer_explain` 不存在 |
| GREEN | 本次 feat 提交 | API 2 条 + 集成 1 条 + 路由测试通过；全量单测 `465 passed, 2 skipped`；集成 `56 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 给定 answer_id 返回答案、查询元信息、引用证据快照与审计事件 | `test_admin_explain_returns_full_replay_chain` |
| 2 | 答案不存在返回 404；缺少身份 401；无权角色 403 | `test_admin_explain_returns_full_replay_chain` / `test_admin_explain_auth` |
| 3 | Postgres 联表回放查询完整，未留存提问原文时 raw_text 为 null | `test_postgres_answer_explain_replays_chain` |
| 4 | 统一管理面入口路由 `/admin/answers/{id}/explain` | `tests/api/test_admin_app.py` |

## 已知范围

- 回放依赖已落库的 answers/queries/citations/audit_log，不重跑模型；审计 payload 按库内原样返回。
- 未新增数据库迁移。
