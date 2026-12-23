# TDD 证据：统一管理面 ASGI 入口

- 任务：把各 `create_admin_*_app` 组合到同一 ASGI 路由（FR-08 管理面收口）
- 测试命令：`.venv/bin/pytest tests/api/test_admin_app.py tests/test_assembly.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `b7b19e5 test: 统一管理面 ASGI 入口路由与装配测试（RED）` | `ModuleNotFoundError: kb.api.admin_app`（预期失败） |
| GREEN | 本次 feat 提交 | `15 passed`；全量单测 `441 passed, 2 skipped, 46 deselected`；新增文件 `ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 管理面按路径分发到对应子应用 | `tests/api/test_admin_app.py::test_compose_admin_apps_routes_by_path_with_takedown_precedence` |
| 2 | `/admin/sources/{id}/takedown` 优先归文档管理处理 | 同上 |
| 3 | 未配置服务/未知路径返回 404 JSON | `test_compose_admin_apps_skips_unconfigured_routes` |
| 4 | `create_admin_app` 将真实服务注入统一入口 | `test_create_admin_app_wires_services_into_one_app` |
| 5 | `build_admin_app_from_env` 可从环境装配全部管理服务 | `tests/test_assembly.py::test_admin_app_from_env_composes_all_services` |

## 已知范围

- 统一入口只收口管理面 `create_admin_*_app`；用户面 `/v1/*` 仍在 `kb/api/app.py`。
- 本轮未新增数据库迁移，集成测试无需重跑迁移。
