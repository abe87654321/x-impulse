# TDD 证据：集成测试补强、渠道签名/门户同步、FR-16-05 资源隔离

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| 集成测试补强 | 本次提交 | 新增 user_favorites / 会话导出 / 运营看板 Postgres 集成测试 3 条通过 |
| RED | `test: FR-07 渠道签名校验测试（RED）` | `ChannelSignatureError` 不存在 |
| GREEN | 本次提交 | 渠道签名校验与门户服务端同步通过 |
| GREEN | 本次提交 | FR-16-05 资源隔离策略与 pipeline gate 通过；全量单测 `505 passed, 2 skipped`；集成 `66 passed` |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 服务端收藏/历史 Postgres 持久化与所有权校验 | `tests/api/test_user_library_integration.py` |
| 2 | 会话导出 Postgres 查询与权限校验 | `tests/api/test_session_export_integration.py` |
| 3 | 运营看板 Postgres 指标与检索失败 Top-N | `tests/governance/test_operations_dashboard_integration.py` |
| 4 | WeCom/DingTalk/Slack 签名校验；配置密钥后错误签名返回 401 | `tests/api/test_fr07_signatures.py` |
| 5 | 门户 UI 接入 `/v1/history` 与 `/v1/favorites` | `tests/api/test_fr07_channels.py` |
| 6 | 资源隔离策略默认/校验/窗口判定/跨午夜窗口；pipeline 拒绝抛出 `IndexingDeferredError` | `tests/governance/test_resource_isolation.py` |
| 7 | 管理面 `/admin/settings/resource-isolation` GET/PUT 与 agent 写禁止 | `tests/api/test_admin_resource_isolation.py` |

## 已知范围

- 签名校验仅在配置 `KB_WECOM_TOKEN` / `KB_DINGTALK_SECRET` / `KB_SLACK_SIGNING_SECRET` 时启用。
- FR-16-05 当前以批处理窗口 + 查询预留容量配置 + pipeline 延后（不 sleep）实现，真实 GPU 并发调度需运行时/外部调度器接入。
