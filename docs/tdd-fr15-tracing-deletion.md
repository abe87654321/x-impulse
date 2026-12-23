# TDD 证据：FR-15-01/02/04 结构化日志、全链路 trace 与删除链路可观测

- 测试命令：`.venv/bin/pytest tests/governance/test_tracing.py tests/api/test_admin_traces_deletion.py tests/indexing/test_suppression_audit.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/governance/test_deletion_observability_integration.py tests/api/test_chat_tracing_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-15-01/02/04 结构化日志/trace/删除链路可观测测试（RED）` | 收集失败：`kb.governance.tracing` / `kb.api.admin_deletion` 不存在 |
| GREEN | 本次 feat 提交 | 单测 479 / 集成 61 全绿；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | trace 记录 rewrite/retrieve_generate span，持久化与 JSON/OTLP 输出结构正确 | `test_trace_spans_roundtrip_and_otlp_shape` |
| 2 | 结构化日志必含字段齐全，输出 JSON 行含 trace_id/耗时/outcome | `test_structured_log_event_required_fields_and_json` |
| 3 | 管理面 trace 查询（json/otlp/404/鉴权） | `test_admin_traces_get_json_and_otlp` |
| 4 | 管理面删除链路可观测（位置成功/失败/错误/限制处理/抑制命中；400/401） | `test_admin_deletion_observability_endpoint` |
| 5 | Postgres `query_traces` 存取与删除可观测 SQL 聚合 | `test_postgres_trace_store_and_deletion_observability` |
| 6 | ChatService ask 记录 trace span 与结果字段 | `test_chat_ask_records_trace_spans` |
| 7 | 抑制清单文档/chunk 命中写 security `suppression_hit` 审计 | `test_suppression_hits_emit_security_audit_events` |
| 8 | 管理面入口 `/admin/traces`、`/admin/deletion` 路由 | `tests/api/test_admin_app.py` |

## 已知范围

- 新增迁移 `0008_query_traces.sql`（表数 34）；payload 不存提问原文。
- span 目前覆盖 rewrite / retrieve_generate / persist 等应用层阶段；检索内部召回/重排细粒度需进一步在 HybridRetriever 埋点。

## 补充：FR-15-02 检索/生成细粒度 span

- 新增 `set_current_trace/reset_current_trace/add_current_span`（contextvar 传递当前请求 trace）。
- `Retriever` 增加 `cache_lookup`、`bm25_vector_recall`、`fusion`、`permission_revalidate`、`rerank` span；
  `AnswerService` 增加 `retrieval`、`generation`、`citation_binding` span。
- 测试：`tests/retrieval/test_retrieval_tracing.py`（2 条通过）。
