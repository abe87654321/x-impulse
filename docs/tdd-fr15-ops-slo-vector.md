# TDD 证据：FR-15-06/07/08 运营看板、SLO 燃尽、向量库健康

- 测试命令：`.venv/bin/pytest tests/governance/test_operations_dashboard.py tests/governance/test_vector_health.py tests/api/test_admin_ops_health.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-15-06/07/08 运营看板/SLO/向量库健康测试（RED）` | 收集失败：相关模块不存在 |
| GREEN | 本次 feat 提交 | 单测 485 / 集成 61 全绿；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 运营看板计算空答率/低置信占比/点踩率并汇总检索失败 Top-N 与盲区 | `test_operations_dashboard_computes_rates_and_top_failures` |
| 2 | SLO 目标读写、角色鉴权、三项目标合规性与燃尽报告/告警 | `test_slo_targets_report_and_role_checks` |
| 3 | Qdrant 健康探测解析 collection/cluster，不可达返回 reachable=false | `test_qdrant_health_probe_parses_collection_and_cluster_info` |
| 4 | 管理面运营看板/ SLO / 向量库健康接口鉴权与参数校验 | `tests/api/test_admin_ops_health.py` |
| 5 | 统一管理面入口路由 `/admin/operations`、`/admin/observability/slo`、`/admin/observability/vector-health` | `tests/api/test_admin_app.py` |

## 已知范围

- 新增模块均无数据库迁移；运营看板/SLO 读取既有 answers/queries/feedback/citations 数据。
- 向量库健康对 Qdrant 未暴露的 memory_bytes 等字段显式返回 null；本地内存向量库返回 provider=memory。
