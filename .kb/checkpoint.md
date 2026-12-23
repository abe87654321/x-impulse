# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T12:54:16+00:00 |
| HEAD | `d1c152c0fcfd`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`463 passed, 2 skipped, 55 deselected`（0.95s，无需数据库） |
| 集成测试 | 实跑：`55 passed, 465 deselected`（30.31s，`make up` 后；已应用迁移 0004、0005） |

## 1. 手头这一步

- **FR-14-04/06/08 生成式 AI 合规**（`d1c152c`）：
  - `kb/governance/ai_compliance.py`：
    - 设置键 `compliance.forbidden_topics`（禁答关键词列表，去重、角色鉴权）；
      `compliance.aigc_label`（`enabled` + `text`，默认关闭）；
    - `match_forbidden` 大小写不敏感子串匹配；
    - `record_blocked` 写 audit category=security action=`forbidden_topic_blocked`；
    - `submit_appeal` 写 audit action=`interception_appeal`。
  - `ChatService.ask/ask_stream` 在检索/精选问答前检查禁答话题，命中返回拒答
    （refusal_reason=`forbidden_topic`）并记审计；启用 AIGC 标识时非拒答答案文本追加标识，
    流式输出追加一条标识 sentence 事件（审计 source 记 `forbidden_topic` / `curated_qa` / 默认 retrieval）。
  - `kb/api/admin_compliance.py`：`GET /admin/compliance/settings`、
    `PUT /admin/compliance/forbidden-topics`、`PUT /admin/compliance/aigc-label`
    （agent 写 403）；`admin_app.py` 新增 `/admin/compliance` 路由。
  - `kb/api/app.py`：新增 `POST /v1/interception-appeals`（需 `x-principal-id`，
    body tenant_id/query_id/reason，写审计；未注入服务 503）。
  - `build_chat_service_from_env` / `build_app_from_env` / `build_admin_app_from_env`
    均已注入 AiComplianceService。
  - 证据文档 `docs/tdd-ai-compliance.md`；`docs/progress.md` 更新为 463 单测 / 55 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 禁答话题用 LLM/语义分类 | 当前无分类模型依赖且需要确定性可审计；先做确定性关键词子串匹配并记录 topic |
| AIGC 标识写到全局响应 header | 需求要求输出内容标注且方式可配置；改为在答案文本/流式句子中追加配置文本 |
| 拦截申诉新建表 | 只读合规留痕走 `audit_log` 的 security category 即可满足审计核查，避免无必要迁移 |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35/A-36/A-37 的结论在 `.kb/decisions.md`。）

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

- 可选后续：FR-14-05 知识来源授权依据记录与入库阻断、FR-14-07 人工干预（答案下架/紧急停用类问答）、
  FR-14-09 答案可解释回放；FR-15-01/02 结构化日志与全链路 trace、FR-15-04 删除链路实时可观测；
  Q-16 评测集到位后标定融合权重/Top-K/重排。需先确认优先级。
- 本轮未做 `mypy` 全量检查；新增文件 `ruff check` 已通过。

## 5. 本次会话未解决的疑问

- FR-14-05 尚未实现：知识源授权依据/使用范围字段与未授权阻断入库。
- FR-14-07 的“答案下架/紧急停用某类问答”目前只有文档屏蔽/精选问答 retired/禁答话题等间接能力。
- `suppression_hits` 指标仍依赖后续在抑制命中路径写 audit `suppression_hit`。
- 生产环境需应用迁移 `0004_feedback_workflow.sql` 与 `0005_eval_runs.sql`。
