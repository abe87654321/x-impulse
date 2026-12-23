# TDD 证据：FR-16-05 运行时门禁、渠道联调工具/浏览器 E2E、覆盖率与部署收尾

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| TDD | 本次提交 | 单测 511 / 集成 68 全绿；mypy 144 文件 0 error；ruff 全绿；组合覆盖率 88% |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | `RuntimeIndexingGate` 消费 `max_index_concurrency`：首个租约允许、第二个拒绝、release 后可再次获取 | `tests/governance/test_index_runtime.py` |
| 2 | 查询负载超过 `100 - query_reserved_capacity_pct` 时拒绝索引（`query_reserved_capacity`） | 同上 |
| 3 | 策略关闭时不受容量/并发限制；pipeline run 持有并释放租约 | 同上 / `tests/governance/test_resource_isolation.py` |
| 4 | 渠道真实 HTTP POST 路径（本地 HTTP 服务器）与平台 errcode 报错 | `tests/api/test_channel_smoke_and_browser.py::test_urllib_outbound_transport_posts_json_and_handles_platform_error` |
| 5 | 渠道凭据就绪检查/`--send` 冒烟 | `test_channel_smoke_readiness_and_send` |
| 6 | Chromium headless 加载门户并渲染服务端历史/收藏 | `test_portal_browser_e2e_loads_server_history_and_favorites` |
| 7 | 部署环境配置成对校验（审计/S3/KMS/渠道/Qdrant） | `tests/governance/test_deploy_check.py` |
| 8 | 数据库表数 36 与关键迁移表检查 | `tests/governance/test_deploy_check_integration.py` |

## 覆盖率

- 命令：`coverage run -m pytest -m "not integration"` + `coverage run -a -m pytest -m integration`
- 结果：**88%**（12801 statements / 1490 miss）；24 文件 100% 覆盖。

## 补充：多副本并发租约与浏览器点击 E2E

- `PostgresSlotLeaseBackend` 用 PostgreSQL advisory lock 尝试 slot 0..max-1，跨多个
  `RuntimeIndexingGate` 实例验证互斥与释放；集成测试
  `tests/governance/test_index_runtime_integration.py`。
- 门户与侧边栏通过 Chromium CDP（Node 内置 WebSocket）真实点击提问，断言回答正文与引用渲染；
  测试 `test_portal_and_sidebar_browser_ask_click_interaction`（请求等待改为轮询避免慢机抖动）。
- 最终集成测试 `70 passed`。
