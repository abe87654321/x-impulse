# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:43:13+00:00 |
| HEAD | `c3664fcf28f9`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`495 passed, 2 skipped, 63 deselected`（1.16s，无需数据库） |
| 集成测试 | 实跑：`63 passed, 497 deselected`（36.85s，`make up` 后；已应用迁移 0004~0009） |

## 1. 手头这一步

- **FR-10-04 线上抽检**（`318019a`）：
  - 迁移 `0009_online_review.sql` 新增 `online_review_samples`（表数 35；Makefile/CI/progress 同步）。
  - `kb/governance/online_review.py`：可配抽检比例 `evaluation.online_sample_rate`，
    answer_id 哈希确定性抽样、待评审/已评审状态、1~5 分评分与备注、重复评审拒绝、审计；
    管理面 `/admin/review/*`；`ChatService._persist_answer` 持久化后触发抽样（异常不影响答案）。
- **FR-15-02 检索内部细粒度 span**（`32ceeb1`）：
  - `kb/governance/tracing.py` 增加 contextvar `set_current_trace/reset_current_trace/add_current_span`。
  - `Retriever` 增加 `cache_lookup` / `bm25_vector_recall` / `fusion` / `permission_revalidate` /
    `rerank` span；`AnswerService` 增加 `retrieval` / `generation` / `citation_binding` span；
    `ChatService` 在检索生成调用期间绑定当前 trace context。测试 `tests/retrieval/test_retrieval_tracing.py`。
- **FR-07 用户端与接入渠道（部分）**（`c3664fc`）：
  - `kb/api/portal_ui.py`：`/`、`/portal` 响应式单页 UI（中英切换、历史、收藏、Markdown 导出、提问）；
  - `kb/api/channels.py` + app 路由：`POST /v1/channels/{wecom|dingtalk|slack}/webhook`
    payload 解析并复用 `ChatService.ask`；
  - `POST /v1/retrieval` 开放检索 API（需 `x-principal-id`，走 `ChatService.enforce_rate_limit`）；
  - `kb/api/answer_access.py` + `GET /v1/answers/{answer_id}`：答案/引用查询与分享权限（提问人或管理员角色）；
  - TDD 证据 `docs/tdd-fr07-channels.md`；`docs/progress.md` 更新为 495 单测 / 63 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 抽检用 `random.random()` | 同 answer 重复调用结果不稳定、难复现；改为 `sha256(tenant+answer_id)` 确定性分桶且唯一索引防重复 |
| 细粒度 span 直接传参穿过 retriever | 会污染核心检索接口签名；改为 contextvar 传递当前请求 trace，未设置 trace 时零副作用 |
| 门户历史/收藏新建服务端表 | 当前用户端无登录体系（网关注入身份），历史/收藏用浏览器 localStorage；分享权限由服务端 `/v1/answers/{id}` 校验 |
| IM webhook 直接假装已接入平台 API | 无真实平台凭据/回调；先提供 payload 解析与应用内应答入口，未伪造外部发送 |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35~A-41 的结论在 `.kb/decisions.md`。）

## 3. 卡住的决策

| 编号 | 问题 | 在等谁 |
| --- | --- | --- |
| A-19 | 真实备份系统/桶策略/凭据与非生产验收环境 | 用户/客户基础设施 |
| E-3 | 备份轮转周期具体取值 | 客户基础设施 + 合规 |
| A-15 | 主体级 `raw_object` 按主体重写原文能力 | 产品/合规 |
| Q-16 | 重排模型与 Top-K 默认值，需真实评测基线 | 算法 |

## 4. 下一步

```bash
git push origin master
.venv/bin/pytest -m "not integration" -q
.venv/bin/pytest -m integration -q
```

- FR-07 剩余可选增强：真实企业微信/钉钉/Slack 主动回推 API + 凭据；坐席侧边栏嵌入组件；
  服务端历史/收藏持久化（当前 localStorage）；更多导出格式（PDF）。
- FR-14-10（P2）按用户要求暂不做。
- 其余：PRD Phase 2/3 项与 Q-16 阻塞项。

## 5. 本次会话未解决的疑问

- IM 渠道未实现签名校验/主动回推平台 API（当前为入站 webhook 解析与应用内应答）。
- 门户 Web UI 为单页静态 HTML，无独立前端工程与自动化浏览器 E2E。
- 生产环境需应用迁移 `0004`~`0009`。
