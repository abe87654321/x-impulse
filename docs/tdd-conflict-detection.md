# TDD 证据：FR-08-09 冲突检测报告

- 测试命令：`.venv/bin/pytest tests/governance/test_conflict_detection.py tests/governance/test_conflict_detection_integration.py tests/api/test_admin_app.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-08-09 冲突检测与报告 API 测试（RED）` | 收集失败：`kb.api.admin_conflicts` 不存在 |
| GREEN | 本次 feat 提交 | 冲突检测/API/集成 8 条通过；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 相似表述极性相反（允许/禁止）被检出为 polarity 冲突 | `test_detect_polarity_conflict_between_similar_chunks` |
| 2 | 去数字后同表述但数值不同被检出为 numeric 冲突；同极性不误报 | `test_detect_numeric_conflict_and_ignore_same_polarity` |
| 3 | 相似度阈值与 limit 生效；服务层校验非法 limit | `test_detect_conflicts_requires_min_similarity_and_limit` / `test_conflicts_service_and_api` |
| 4 | 管理面 `/admin/conflicts` 角色鉴权与 400 校验 | `test_conflicts_service_and_api` |
| 5 | Postgres 仅读取 `status='indexed'` 文档的 chunk | `test_conflict_repository_and_service_report` |
| 6 | 统一管理面入口能路由 `/admin/conflicts` | `test_compose_admin_apps_routes_by_path_with_takedown_precedence` |
