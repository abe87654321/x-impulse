# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T12:30:59+00:00 |
| HEAD | `05bbe116e1bb`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`459 passed, 2 skipped, 52 deselected`（1.63s，无需数据库） |
| 集成测试 | 实跑：`52 passed, 461 deselected`（30.54s，`make up` 后；已应用迁移 0004、0005） |

## 1. 手头这一步

- **FR-15-03/05 可观测性**（`05bbe11`）：
  - `kb/governance/observability.py`：
    - `OperationalMetrics` / `PostgresObservabilityRepository`（只读既有表：queries/answers/
      citations/feedback/suppression_list/erasure_scopes/audit_log/query_cache）；
    - Prometheus 文本渲染：`kb_questions_total`、`kb_answers_total`、`kb_refusals_total`、
      `kb_refusal_rate`、`kb_citation_coverage_ratio`、answer latency/ttft avg/p95、
      `kb_query_cache_entries`、`kb_feedback_downvotes_total`、`kb_suppression_list_entries`、
      `kb_suppression_hits_total`、`kb_erasure_scopes_pending/failed`、`kb_security_alerts_total`、
      `kb_batch_extraction_alerts_total`；
    - `ObservabilityService.alerts` 阈值可配（`observability.alert_rules` 存 `service_settings`，
      默认 suppression>50 / security>10 / erasure_pending>20；`update_rules` 使用默认设置写角色）。
  - `kb/api/admin_observability.py`：`GET /admin/observability/alerts`、
    `PUT /admin/observability/alerts/rules`（agent 写 403）；
  - `kb/api/app.py` 新增 `GET /metrics?tenant_id=default&window_minutes=60`，返回 Prometheus
    文本（未注入 observability 返回 503）；
  - `admin_app.py` 新增 `/admin/observability` 路由；`build_admin_app_from_env` 与
    `build_app_from_env` 均已注入 ObservabilityService；
  - 证据文档 `docs/tdd-observability.md`；`docs/progress.md` 更新为 459 单测 / 52 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| `/metrics` 要求身份头 | Prometheus 抓取惯例与 `/health` 一致；只暴露聚合指标不含原文，支持 tenant_id 查询参数 |
| 告警阈值硬编码 | 违反 FR-15-05“不改代码可调阈值”；改为落 `service_settings` 并提供管理面 PUT |
| 指标新开表存时序 | 当前直接从既有业务表聚合即可，不增加 schema/迁移负担；真实时序需 TSDB 接入时再换 |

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

- 可选后续：FR-15-01/02 结构化日志与全链路 trace、FR-15-04 删除链路实时可观测、
  FR-14 生成式 AI 合规（禁答话题/AIGC 标识/授权依据/拦截申诉）或 PRD 其余 Phase 2/3 项，
  需先确认优先级；Q-16 评测集到位后标定融合权重/Top-K/重排。
- 本轮未做 `mypy` 全量检查；新增文件 `ruff check` 已通过。

## 5. 本次会话未解决的疑问

- `suppression_hits` 目前依赖 `audit_log.action='suppression_hit'`，抑制清单命中尚需在各命中路径写入该审计事件。
- 生产环境需应用迁移 `0004_feedback_workflow.sql` 与 `0005_eval_runs.sql`。
- 评测执行器需部署组合根注入（`build_admin_app_from_env(eval_runner=...)`）。
