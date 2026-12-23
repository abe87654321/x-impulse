# TDD 证据：FR-14-05 知识来源授权依据与入库阻断

- 测试命令：`.venv/bin/pytest tests/ingestion/test_source_authorization.py tests/api/test_admin_sources.py -q`
  与 `DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest tests/ingestion/test_source_authorization_integration.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-14-05 知识来源授权依据与入库阻断测试（RED）` | 收集失败：`kb.ingestion.source_authorization` 不存在 |
| GREEN | 本次 feat 提交 | 单元/API 6 条 + 集成 1 条通过；全量单测 `468 passed, 2 skipped`；集成 `57 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 未登记授权依据时 `IndexingPipeline.run` 抛 `SourceUnauthorizedError` 且不写入 | `test_unauthorized_source_is_blocked_from_indexing` |
| 2 | 单篇 `index_ref` 同样阻断未授权源 | `test_unauthorized_source_is_blocked_on_single_document_index` |
| 3 | 登记授权依据后正常索引 | `test_authorized_source_is_indexed_normally` |
| 4 | `SourceRegistry` 持久化/更新授权依据与使用范围；Postgres checker 布尔判定；未授权无文档入库，授权后入库 | `test_source_registry_records_authorization_and_pipeline_blocks_until_set` |
| 5 | 管理面知识源 API 接受并返回 authorization_basis / usage_scope | `tests/api/test_admin_sources.py` |

## 已知范围

- 迁移 `0006_source_authorization.sql` 仅加两列（表数仍为 32）。
- 入库阻断通过向 `IndexingPipeline` 注入 `SourceAuthorizationChecker` 实现；`kb/demo.py` 已注入并带演示授权记录。
- 生产装配若另有自建 pipeline，需要显式注入 `PostgresSourceAuthorizationChecker`。
