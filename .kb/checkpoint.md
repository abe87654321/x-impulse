# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:10:52+00:00 |
| HEAD | `a123321e3cab`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`468 passed, 2 skipped, 57 deselected`（1.15s，无需数据库） |
| 集成测试 | 实跑：`57 passed, 470 deselected`（34.94s，`make up` 后；已应用迁移 0004/0005/0006） |

## 1. 手头这一步

- **FR-14-05 知识来源授权依据与入库阻断**（`a123321`）：
  - 迁移 `migrations/0006_source_authorization.sql`：`sources` 增加 `authorization_basis text`、
    `usage_scope text`（表数仍 32；本机已应用）。
  - `kb/ingestion/source_authorization.py`：`SourceAuthorizationChecker` Protocol、
    `PostgresSourceAuthorizationChecker`（查询 `authorization_basis` 非空）、
    `SourceUnauthorizedError`。
  - `PostgresSourceRegistry` `SourceRecord` 增加两字段，create/update/list/get SQL 同步；
    `kb/api/admin_sources.py` 的 CREATE/UPDATE 白名单接受两字段。
  - `IndexingPipeline` 新增 `authorization: SourceAuthorizationChecker | None`，
    `run` 与 `index_ref` 入口调用 `_ensure_authorized()`，未授权抛 `SourceUnauthorizedError`。
  - `kb/demo.py` 写入演示授权依据/使用范围并给 pipeline 注入 checker。
  - 证据文档 `docs/tdd-source-authorization.md`；`.kb/decisions.md` 新增 A-38；
    `docs/progress.md` 更新为 468 单测 / 57 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 在 `PostgresDocumentStore` 默认强制查 sources | 会让大量既有同步/删除集成测试的种子源因无授权字段而失败，且 Store 职责应偏持久化；改为 `IndexingPipeline` 显式注入 checker，生产/demo 必须注入 |
| 新建知识源授权表 | 每源一条 1:1 记录，直接加在 `sources` 两列即可，避免无必要迁移与 join |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35/A-36/A-37/A-38 的结论在 `.kb/decisions.md`。）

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

- 可选后续：FR-14-07 人工干预（答案下架/紧急停用类问答）；FR-15-01/02 结构化日志与全链路 trace、
  FR-15-04 删除链路实时可观测；Q-16 评测集到位后标定融合权重/Top-K/重排。需先确认优先级。
- 本轮未做 `mypy` 全量检查；新增文件 `ruff check` 已通过。

## 5. 本次会话未解决的疑问

- `suppression_hits` 指标仍依赖后续在抑制命中路径写 audit `suppression_hit`。
- 生产环境需应用迁移 `0004_feedback_workflow.sql`、`0005_eval_runs.sql`、
  `0006_source_authorization.sql`；本机均已应用。
