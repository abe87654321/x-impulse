# TDD 证据：FR-14 生成式 AI 合规（禁答话题 / AIGC 标识 / 拦截申诉）

- 测试命令：`.venv/bin/pytest tests/governance/test_ai_compliance.py tests/api/test_admin_compliance.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/api/test_chat_compliance_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-14 禁答话题/AIGC 标识/拦截申诉测试（RED）` | 收集失败：`kb.api.admin_compliance` 不存在 |
| GREEN | 本次 feat 提交 | 单元/API 5 条 + 集成 3 条通过；全量单测 `463 passed, 2 skipped`；集成 `55 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 禁答话题配置持久化、去重校验、角色鉴权与大小写不敏感匹配 | `test_forbidden_topics_match_and_role_checks` |
| 2 | 禁答命中在 ask/ask_stream 拒答、不触发检索生成、写 security 审计 | `test_forbidden_topic_blocks_ask_and_stream_with_audit` |
| 3 | AIGC 标识配置与校验；启用后 ask 文本与流式输出追加标识 | `test_aigc_label_config_and_validation` / `test_aigc_label_appended_when_enabled` |
| 4 | 拦截申诉接口要求身份与理由，写 `interception_appeal` 审计 | `test_interception_appeal_writes_security_audit` / `test_interception_appeal_endpoint_records_audit` |
| 5 | 管理面配置 API、角色鉴权与 agent 写禁止 | `tests/api/test_admin_compliance.py` |
| 6 | 统一管理面入口路由 `/admin/compliance` | `tests/api/test_admin_app.py` |

## 已知范围

- 禁答匹配为确定性关键词子串匹配（非语义分类）；命中依据原问题文本。
- 未新增数据库迁移，配置存 `service_settings`。
