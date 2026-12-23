# TDD 证据：FR-10-04 线上抽检

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-10-04 线上抽检抽样/评审测试（RED）` | 收集失败：`kb.governance.online_review` 不存在 |
| GREEN | 本次 feat 提交 | 单测 488 / 集成 62 全绿；`ruff check` 通过 |

- 可配抽检比例（`evaluation.online_sample_rate`）按 answer_id 哈希确定性抽样；
- 待评审样本管理、人工 1~5 分评分与备注、重复评审拒绝、审计记录；
- `ChatService._persist_answer` 后自动触发抽检（异常不影响答案返回）；
- 管理面 `/admin/review/*`；新增迁移 `0009_online_review.sql`（表数 35）。
