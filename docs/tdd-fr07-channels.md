# TDD 证据：FR-07 用户端与接入渠道（部分）

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-07 门户/开放检索/引用查询/IM webhook 测试（RED）` | 收集失败：`kb.api.answer_access` 等不存在 |
| GREEN | 本次 feat 提交 | 单测 495 / 集成 63 全绿；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | Web 门户 `/`、`/portal` 返回响应式单页（中英切换/历史/收藏/导出/提问） | `test_portal_ui_is_served_and_covers_features` |
| 2 | 企业微信/钉钉/Slack webhook payload 解析与统一问答转发 | `test_parse_channel_payloads` / `test_channel_webhook_routes_to_chat_service` |
| 3 | 开放检索 API 需要身份、走限流并返回权限过滤后的命中 | `test_open_retrieval_api_requires_identity_and_handles_rate_limit` |
| 4 | 答案与引用查询校验提问人所有权/管理员角色 | `test_answer_citation_lookup_enforces_owner_permission` / `test_answer_access_owner_and_admin_permissions` |

## 已知范围

- IM 渠道提供 webhook 消息解析与应用内问答返回，未对接企业微信/钉钉/Slack 平台主动回推 API 与真实凭据。
- 门户历史/收藏为浏览器 localStorage；分享权限由 `/v1/answers/{id}` 服务端校验。
