# TDD 证据：FR-14-07 人工干预机制

- 测试命令：`.venv/bin/pytest tests/governance/test_human_intervention.py tests/api/test_admin_intervention.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/governance/test_human_intervention_integration.py tests/api/test_chat_compliance_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-14-07 人工干预（答案下架/紧急停用问答）测试（RED）` | 收集失败：`kb.api.admin_intervention` 不存在 |
| GREEN | 本次 feat 提交 | 单元/API/集成全部通过；全量单测 `471 passed, 2 skipped`；集成 `59 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 答案下架需管理/专家角色，记录理由/操作者/时间并写审计，重复下架幂等 | `test_answer_takedown_records_audit_and_is_idempotent` |
| 2 | 紧急停用问答关键词可配置、大小写不敏感匹配、停用后不命中、写审计 | `test_qa_kill_switch_config_match_and_audit` |
| 3 | 管理面下架/列表/停用开关 API 与 agent/员工限制 | `test_admin_intervention_takedown_and_kill_switch` |
| 4 | 命中紧急停用关键词时 ask/ask_stream 拒答 `qa_disabled`，不触发检索生成，写 security 审计 | `test_emergency_qa_kill_switch_blocks_ask_and_stream` |
| 5 | Postgres `answer_takedowns` 持久化与缺失答案 404 语义 | `test_answer_takedown_postgres_flow` |
| 6 | 统一管理面入口路由 `/admin/intervention` | `tests/api/test_admin_app.py` |

## 已知范围

- 新增迁移 `0007_human_intervention.sql`（`answer_takedowns` 表，表数 33）。
- “答案下架”目前记录状态并审计；答案历史展示接口尚未实现，因此未在下游读取路径做隐藏过滤。
- 专家复核复用 FR-08-07 反馈处理流程。
