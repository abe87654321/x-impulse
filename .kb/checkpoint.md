# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T12:18:12+00:00 |
| HEAD | `fbd8da6bb8cb`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`453 passed, 2 skipped, 51 deselected`（0.89s，无需数据库） |
| 集成测试 | 实跑：`51 passed, 455 deselected`（31.36s，`make up` 后；已应用迁移 0004、0005） |

## 1. 手头这一步

- **管理面统一导航页**（`c162a4b`）：`kb/api/admin_app.py` 的 `GET /admin` 与 `/admin/ui`
  返回统一导航 HTML（配置页、用量看板、诊断面板入口 + 各管理 API 链接）；静态页不要求身份头。
- **FR-10 评测与质量运营**（`fbd8da6`）：
  - 迁移 `migrations/0005_eval_runs.sql` 新增 `eval_runs` 表（表数 32；Makefile/CI/progress 已同步）。
  - `kb/governance/evaluation_ops.py`：评测集（`evs_`）、用例（`evc_`，入集强制 PII 脱敏，
    `eval_cases.pii_redacted=true`）、自动评测（命中/引用正确/幻觉/拒答率 + 分场景报表 + 坏例归因
    `knowledge_missing`/`retrieval_failure`/`generation_failure`）、回归对比（指标回退检测
    `max_drop` 默认 0.02）、从点踩反馈生成用例（提问原文未留存则拒绝）、版本快照
    `set_version`；评测运行记录 `eval_runs` 只存结构化指标/失败阶段，不落原文。
  - `kb/api/admin_eval.py`：`/admin/eval/sets`、`/sets/{id}`、`/sets/{id}/cases`、
    `/sets/{id}/cases/from-feedback`、`/sets/{id}/run`、`/runs/{id}`、`/compare`；
    writers=knowledge_admin/system_admin，agent 写 403。
  - `admin_app.py` 新增 `evaluation` 路由 `/admin/eval`；`build_admin_app_from_env` 新增
    `eval_runner: EvaluationRunner | None` 注入（未注入时 run 返回 400）。
  - 证据文档 `docs/tdd-evaluation-ops.md`；`.kb/decisions.md` 新增 A-37（eval_runs 六问自检）。
  - `docs/progress.md` 已更新：453 单测 / 51 集成 / 32 表。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 评测结果只放内存或 service_settings | 回归对比需要跨请求读取历史运行且要能追溯版本/参数；改为迁移 0005 新建 `eval_runs` 表 |
| 评测结果保存完整问题/答案原文 | 会把含 PII 的线上内容二次沉淀成长期数据；只存结构化指标与失败阶段，用例本身入集前强制脱敏 |
| 管理面导航页要求身份头 | 与现有各单页 UI（配置页/用量页/诊断页）一致，静态导航页免鉴权，实际接口仍强制身份 |
| 反馈转评测集在原文未留存时用空问题占位 | 会产生不可复现的假样例；明确拒绝并报错 |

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

- 可选后续：FR-14 生成式 AI 合规/FR-15 可观测性（Prometheus 指标、安全告警、删除链路可观测）
  及 PRD 其余 Phase 2/3 项需先确认优先级；Q-16 评测集到位后标定融合权重/Top-K/重排。
- 本轮未做 `mypy` 全量检查；新增文件 `ruff check` 已通过。

## 5. 本次会话未解决的疑问

- 生产环境需应用迁移 `0004_feedback_workflow.sql` 与 `0005_eval_runs.sql`；本机已应用。
- 评测执行器需在部署组合根注入（`build_admin_app_from_env(eval_runner=...)`）。
