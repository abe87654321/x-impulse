# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:29:49+00:00 |
| HEAD | `6fd684827d46`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`479 passed, 2 skipped, 61 deselected`（1.66s，无需数据库） |
| 集成测试 | 实跑：`61 passed, 481 deselected`（37.20s，`make up` 后；已应用迁移 0004~0008） |

## 1. 手头这一步

- **FR-15-01/02 结构化日志 schema 与全链路 trace**（`6fd6848`）：
  - 迁移 `migrations/0008_query_traces.sql` 新增 `query_traces` 表（表数 34；
    Makefile/CI/progress 同步）。
  - `kb/governance/tracing.py`：`Span` / `QueryTrace` / `QueryTracer` /
    `InMemoryTraceStore` / `PostgresTraceStore` / `TraceQueryService`；
    `QueryTrace.to_otlp()` 输出 OTLP JSON；`StructuredLogEvent` + `REQUIRED_LOG_FIELDS`
    校验必含字段并由 `StructuredLogLogger` 输出 JSON 行。
  - `ChatService` 新增 `tracer: QueryTracer | None`，ask/ask_stream 记录 `rewrite` /
    `retrieve_generate` / `persist` span，并在结束后持久化 trace + 写结构化日志；
    `build_chat_service_from_env` 已注入。
  - `kb/api/admin_traces.py`：`GET /admin/traces/{trace_id}?format=json|otlp`；
    `admin_app.py` 路由 `/admin/traces`，`build_admin_app_from_env` 注入。
- **FR-15-04 删除链路可观测**：
  - `kb/governance/deletion_observability.py`：`DeletionObservabilityService` /
    `PostgresDeletionObservabilityRepository`；按 `location_type` 聚合 erasure_scopes
    成功/失败/待处理/跳过/逻辑→物理平均耗时/最近错误，最近 20 条擦除请求、限制处理对象数、
    抑制清单条目与命中数、未关闭请求数。
  - `kb/api/admin_deletion.py`：`GET /admin/deletion/observability?window_minutes=1440`；
    `admin_app.py` 路由 `/admin/deletion`，`build_admin_app_from_env` 注入。
  - `IndexingPipeline` 新增可选 `audit`，文档/chunk 抑制命中写 audit
    category=security action=`suppression_hit`（让抑制命中指标可增长）。
  - 证据文档 `docs/tdd-fr15-tracing-deletion.md`；`.kb/decisions.md` 新增 A-40；
    `docs/progress.md` 更新为 479 单测 / 61 集成 / 34 表。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| trace 只放进程内 dict | 服务需无状态、多副本；改为迁移 0008 落 `query_traces`（测试仍可用 InMemoryTraceStore） |
| trace 写入 audit_log 新 category | audit_log 的 category CHECK 不能随意扩且会受哈希链/保留归档影响；独立 `query_traces` 更干净 |
| 删除链路可观测重新造埋点表 | 既有 `erasure_scopes.status/logical_completed_at/physical_completed_at/last_error` 已足够聚合，直接读既有表，避免冗余写入 |
| 抑制命中静默跳过 | 命中写 `audit_log.action='suppression_hit'`，既满足 FR-15-05 告警口径也让 `kb_suppression_hits_total` 有数据来源 |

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

- FR-15 剩余 P1：FR-15-06 运营视角看板（空答率/低置信占比/点踩率/检索失败 Top-N/盲区）、
  FR-15-07 SLO 定义与错误预算燃尽、FR-15-08 向量库健康（segment/compaction/内存/副本）。
- FR-15-02 的 span 目前在应用层记录；检索内部召回/重排细粒度埋点可作为后续增强。
- FR-14-10（P2）按用户决定暂不做。

## 5. 本次会话未解决的疑问

- `ChatService` 的 `query_traces` 持久化与日志目前按请求写；高并发下写入开销需压测评估。
- 生产环境需应用迁移 `0004`～`0008`。
