# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:06:42+00:00 |
| HEAD | `973d85b4167b`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`465 passed, 2 skipped, 56 deselected`（1.43s，无需数据库） |
| 集成测试 | 实跑：`56 passed, 467 deselected`（31.00s，`make up` 后；已应用迁移 0004、0005） |

## 1. 手头这一步

- **FR-14-09 模型行为可解释**（`973d85b`）：
  - `kb/governance/answer_explain.py`：`AnswerExplainService` / `PostgresAnswerExplainRepository`
    / `AnswerExplanation` / `AnswerNotFoundError`；按 answer_id 联表回放：
    - answer（text/refused/refusal_reason/model/latency/ttft/created_at）
    - query（principal/actor/assurance/channel/raw_text（仅留存时非空）/text_hash/text_length/
      intent_class/rewritten_text 等）
    - citations（locator + `chunk_content_hash`/`chunk_version`/`doc_version` 证据快照）
    - audit_events（target 指 answer/query 或 payload.query_id 匹配，倒序最多 100 条）
  - `kb/api/admin_explain.py`：`GET /admin/answers/{answer_id}/explain`；读者角色含
    knowledge_admin/system_admin/security_auditor/implementation_consultant/expert；
    不存在的答案 404。
  - `admin_app.py` 新增 `/admin/answers/*/explain` 路由；`build_admin_app_from_env` 已注入。
  - 证据文档 `docs/tdd-answer-explain.md`；`docs/progress.md` 更新为 465 单测 / 56 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 回放时重新调用检索/生成 | 线上答案可能是历史证据快照，重跑无法证明“当时依据了什么”；改为读库内 answer/citation/audit 快照 |
| 新建 explanations 表 | 现有 answers/queries/citations/audit_log 已足够还原链路，避免无必要迁移 |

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
  FR-15-01/02 结构化日志与全链路 trace、FR-15-04 删除链路实时可观测；
  Q-16 评测集到位后标定融合权重/Top-K/重排。需先确认优先级。
- 本轮未做 `mypy` 全量检查；新增文件 `ruff check` 已通过。

## 5. 本次会话未解决的疑问

- FR-14-05 尚未实现：知识源授权依据/使用范围字段与未授权阻断入库。
- FR-14-07 的“答案下架/紧急停用某类问答”目前只有文档屏蔽/精选问答 retired/禁答话题等间接能力。
- `suppression_hits` 指标仍依赖后续在抑制命中路径写 audit `suppression_hit`。
- 生产环境需应用迁移 `0004_feedback_workflow.sql` 与 `0005_eval_runs.sql`。
