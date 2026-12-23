# TDD 证据：FR-07 剩余增强

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-07 剩余（历史收藏/侧边栏/渠道回推/会话导出）测试（RED）` | 收集失败：`kb.api.channel_outbound` 等不存在 |
| GREEN | 本次 feat 提交 | 单测 500 / 集成 63 全绿；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 服务端收藏/历史 API，收藏需答案提问人权限，支持删除 | `test_favorites_and_history_endpoints` |
| 2 | 坐席侧边栏 `/sidebar` 可嵌入页面 | `test_sidebar_ui_served` |
| 3 | 企业微信/钉钉/Slack 主动回推 sender 与环境配置工厂 | `test_channel_outbound_senders_and_env_factory` |
| 4 | webhook 配置 sender 时回推并返回 reply_sent；未配置不伪造 | `test_webhook_uses_configured_outbound_sender` |
| 5 | 会话导出 Markdown/HTML 与所有权校验 | `test_session_export_markdown_html_and_permission` |

## 已知范围

- 新增迁移 `0010_user_favorites.sql`（表数 36）。
- 渠道签名校验尚未实现；真实平台凭据由环境变量注入。
- PDF 导出通过浏览器打印 HTML 实现，未引入 PDF 渲染依赖。
