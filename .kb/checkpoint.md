# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:35:38+00:00 |
| HEAD | `ca074afef6b0`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`485 passed, 2 skipped, 61 deselected`（1.48s，无需数据库） |
| 集成测试 | 实跑：`61 passed, 487 deselected`（36.10s，`make up` 后；已应用迁移 0004~0008） |

## 1. 手头这一步

- **FR-15-06 运营视角看板**（`ca074af`）：
  - `kb/governance/operations_dashboard.py`：空答率、低置信占比、点踩率、
    检索失败 Top-N、复用 FR-08-08 盲区报告；`OperationsDashboardService` /
    `PostgresOperationsDashboardRepository`。
  - `kb/api/admin_operations.py`：`GET /admin/operations/dashboard`。
- **FR-15-07 SLO 定义与错误预算燃尽**：
  - `kb/governance/slo.py`：`SloTargets`（availability/latency_p95/citation_coverage/window_days）
    存 `observability.slo_targets`；`SloService.report` 输出三项目标实际值、合规性、
    燃尽率、剩余错误预算与 alerts；`update_targets` 角色鉴权。
  - `kb/api/admin_slo.py`：`GET /admin/observability/slo`、
    `PUT /admin/observability/slo/targets`（agent 写 403）。
- **FR-15-08 向量库健康**：
  - `kb/governance/vector_health.py`：`QdrantVectorHealthProbe`（collection 状态/points/
    indexed/optimizer/segments/replicas 观测，不可达显式 false，不编造 memory），
    `MemoryVectorHealthProbe`，`VectorHealthService`。
  - `kb/api/admin_vector_health.py`：`GET /admin/observability/vector-health?collection=`。
- `admin_app.py` 新增路由 `/admin/operations`、`/admin/observability/slo`、
  `/admin/observability/vector-health`（slo/vector-health 在通用 observability 前匹配）；
  `build_admin_app_from_env` 已注入三者（vector probe 按 `KB_VECTOR_STORE` 选择）。
- 证据文档 `docs/tdd-fr15-ops-slo-vector.md`；`docs/progress.md` 更新为 485 单测 / 61 集成；
  FR-15 全部 01~08 已覆盖（P0/P1）。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 运营看板重复实现盲区报告 SQL | 复用 `KnowledgeGapService` 保持口径一致 |
| SLO 单独建时序表存历史燃尽 | 当前直接从既有 answers 聚合即可，避免额外表/迁移；需要历史时再引入 TSDB |
| 向量库健康在字段缺失时填 0 | 会把“未暴露”伪装成“占用为 0”；统一显式返回 null 并在 detail 说明 |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35~A-40 的结论在 `.kb/decisions.md`。）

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

- FR-15 01~08 已全部实现；FR-14 仅剩 FR-14-10（P2，需求未给具体策略，按用户要求暂不做）。
- 其余可选：FR-15-02 检索内部召回/重排细粒度 span 埋点；PRD 其他模块缺口/Phase 2/3 项需确认优先级；
  Q-16 评测集到位后标定融合权重/Top-K/重排。

## 5. 本次会话未解决的疑问

- FR-15-08 的 Qdrant 集群信息依赖 `/collections/{name}/cluster` 接口；不同版本字段可能有差异。
- 运营看板/SLO 尚未补 Postgres 仓库集成测试（SQL 已与现有表结构对齐，单元/API 已覆盖）。
- 生产环境需应用迁移 `0004`～`0008`。
