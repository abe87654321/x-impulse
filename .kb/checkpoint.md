# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:23:13+00:00 |
| HEAD | `e56269bf1e2f`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`471 passed, 2 skipped, 59 deselected`（0.95s，无需数据库） |
| 集成测试 | 实跑：`59 passed, 473 deselected`（34.24s，`make up` 后；已应用迁移 0004~0007） |

## 1. 手头这一步

- **FR-14-07 人工干预机制**（`e56269b`）：
  - 迁移 `migrations/0007_human_intervention.sql` 新增 `answer_takedowns` 表（表数 33；
    Makefile/CI/progress 已同步）。
  - `kb/governance/human_intervention.py`：
    - `HumanInterventionService` + `InMemoryTakedownRepository` / `PostgresTakedownRepository`；
    - `takedown_answer`（角色 knowledge_admin/system_admin/expert；幂等；审计 `answer_taken_down`）；
    - 问答停用开关存 `service_settings` 键 `intervention.qa_kill_switches`，
      `set_kill_switch` 审计 `qa_kill_switch_updated`，`match_disabled_qa` 大小写不敏感子串匹配；
    - `record_blocked` 写 security 审计 `qa_class_disabled_blocked`。
  - `ChatService.ask/ask_stream` 在禁答话题检查前先检查问答停用开关，命中拒绝
    （refusal_reason=`qa_disabled`）并记安全审计；`build_chat_service_from_env` 已注入。
  - `kb/api/admin_intervention.py`：答案下架/列表/停用开关接口；`admin_app.py` 已加
    `/admin/intervention` 路由并注入 `build_admin_app_from_env`。
  - 证据文档 `docs/tdd-human-intervention.md`；`.kb/decisions.md` 新增 A-39；
    `docs/progress.md` 更新为 471 单测 / 59 集成 / 33 表。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 答案下架直接删除/改写 answers 行 | 会破坏审计与引用快照证据；改为独立 `answer_takedowns` 状态表 + 审计 |
| 紧急停用新做一套与禁答话题重复的匹配 | 复用了服务层关键词匹配思路但独立设置键/审计动作，便于区分普通禁答与紧急停用 |
| 答案下架仅写 audit_log 不落表 | 列表查询与幂等判断需要结构化主键，audit 只追加不适合做主状态 |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35~A-39 的结论在 `.kb/decisions.md`。）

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

- FR-14 剩余：FR-14-01/02 备案适用性判定与备案材料输出（P1）、FR-14-10 特殊场景（P2）。
- 之后：FR-15-01/02 结构化日志与 trace、FR-15-04 删除链路实时可观测、FR-15-06~08；
  Q-16 评测集到位后标定参数。本节列出候选，不代表已排期。

## 5. 本次会话未解决的疑问

- “答案下架”尚无历史答案展示读取路径做隐藏过滤（当前只记录状态与审计）。
- `suppression_hits` 指标仍依赖后续在抑制命中路径写 audit `suppression_hit`。
- 生产环境需应用迁移 `0004`～`0007`。
