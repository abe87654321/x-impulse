# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:24:44+00:00 |
| HEAD | `48db55a9c2d4`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`474 passed, 2 skipped, 59 deselected`（1.26s，无需数据库） |
| 集成测试 | 实跑：`59 passed, 476 deselected`（31.76s，`make up` 后；已应用迁移 0004~0007） |

## 1. 手头这一步

- **FR-14-01/02 备案辅助与材料输出**（`48db55a`）：
  - `kb/governance/ai_filing.py`：
    - `AiFilingService` + `PostgresFilingSourceRepository` / `InMemoryFilingSourceRepository`；
    - 配置存 `service_settings` 键 `compliance.ai_filing_profile`（deployment_form、
      public_facing、public_opinion_attributes、model_names、corpus_statement、
      security_measures）；更新需默认设置写角色并写 `filing_profile_updated` 审计；
    - `assess` 依据两个备案条件输出 `likely_not_applicable` / `likely_applicable`、
      理由、清单与免责声明；
    - `materials_for` 输出模型清单、语料说明、知识源授权依据/使用范围、安全措施与生成时间。
  - `kb/api/admin_filing.py`：`GET /admin/compliance/filing`、
    `PUT /admin/compliance/filing/profile`（agent 写 403）；
  - `admin_app.py` 新增 `filing` 路由并置于 `compliance` 前（`/admin/compliance/filing*` 优先）；
    `build_admin_app_from_env` 已注入。
  - 证据文档 `docs/tdd-ai-filing.md`；`docs/progress.md` 更新为 474 单测 / 59 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 备案判定直接给“是否需备案”结论 | 法规有适用性前提，产品只做辅助提示与材料草稿，输出理由+免责声明由客户法务确认 |
| 材料直接读环境变量拼模型清单 | 模型清单与语料说明属客户申报配置，落 `service_settings` 可审计修改 |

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

- FR-14 剩余仅 **FR-14-10 未成年人与特殊场景**（P2，需求未给具体策略）。
- 之后可选：FR-15-01/02 结构化日志与全链路 trace、FR-15-04 删除链路实时可观测、
  FR-15-06~08；Q-16 评测集到位后标定参数。需先确认优先级。

## 5. 本次会话未解决的疑问

- “答案下架”尚无历史答案展示读取路径做隐藏过滤（当前只记录状态与审计）。
- `suppression_hits` 指标仍依赖后续在抑制命中路径写 audit `suppression_hit`。
- 生产环境需应用迁移 `0004`～`0007`。
