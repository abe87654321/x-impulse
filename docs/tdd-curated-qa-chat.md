# TDD 证据：FR-08-06 精选问答接入问答主链路

- 测试命令：`DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/api/test_chat_curated_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-08-06 精选问答接入问答主链路测试（RED）` | `TypeError: ChatService.__init__() got an unexpected keyword argument 'curated_qa'` |
| GREEN | 本次 feat 提交 | 3 条集成测试通过；全量单测 `445 passed, 2 skipped`；集成 `50 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 命中 active 且未过期的精选问答时，`ask` 直接返回标准答案与引用快照，不走检索/生成 | `test_chat_ask_uses_active_curated_qa_without_retrieval` |
| 2 | 流式接口同样优先命中精选问答并输出 sentence/done 事件 | `test_chat_stream_uses_active_curated_qa` |
| 3 | needs_review 或已过期条目不命中，回退到检索生成 | `test_unapproved_or_expired_curated_qa_falls_back_to_retrieval` |
| 4 | 精选问答答案仍走敏感词策略、持久化、计量与审计（审计 `source=curated_qa`） | 同上实现路径，集成持久化断言 |
