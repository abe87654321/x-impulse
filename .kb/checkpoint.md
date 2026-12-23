# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T11:29:53+00:00 |
| HEAD | `f3e4f7795312`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`437 passed, 2 skipped, 46 deselected`（1.28s，无需数据库） |
| 集成测试 | 实跑：`46 passed, 439 deselected`（27.03s，`make up` 后；已应用迁移 0004） |

## 1. 手头这一步

- **本轮完成 FR-08 管理运营闭环六项**（均已提交，单测 + 集成全绿）：
  - **FR-08-02 单篇重跑**（da4a4bd）：`kb/indexing/document_rerun.py::DocumentRerunner`
    （连接器按 external_id 重新定位文档 + `IndexingPipeline.index_ref(force=True)` 强制重切分）；
    `DocumentAdminService.rerun_document` 先取旧 chunk_id，重跑成功后失效检索缓存并返回
    `DocumentRerunResult`；API `POST /admin/documents/{doc_id}/rerun`（502 rerun_failed / 503 rerun_unavailable / 404）。
  - **FR-08-07 反馈处理**（0e7f453）：迁移 `migrations/0004_feedback_workflow.sql` 为 `feedback`
    增加 `assigned_to/resolution_note/updated_at`；`kb/governance/feedback.py`（提交、查看、
    分配专家、resolve/wontfix 状态机、非法迁移 409、审计 category=admin）；
    `POST /v1/feedback` 提交；`kb/api/admin_feedback.py` 管理接口（expert 可处理，agent 写 403）。
  - **FR-08-10 用量分析看板**（5f3bcfe）：`kb/governance/usage_analytics.py`（Postgres SQL 聚合；
    维度 day/department/scenario(=channel)/intent；部门取引用文档 department，无引用归 unknown；
    指标：提问量、活跃用户、解决率、拒答、点赞/点踩、专家咨询量、平均耗时）；
    `GET /admin/usage` + `/admin/usage/ui`。
  - **FR-08-12 系统监控**（6511998）：`kb/governance/system_monitor.py`（DB ping、
    运行/失败同步数、待处理擦除 scope、error 知识源、CPU loadavg、nvidia-smi GPU 探测探测不到显式
    unavailable、响应耗时 avg/p95 含 ttft）；`GET /admin/monitor?window_minutes=`。
  - **FR-08-06 精选问答管理**（9fbf6ff）：`kb/governance/curated_qa.py`（新建 needs_review →
    审核 active/retired；内容变更退回 needs_review；effective_until 失效过滤；match 命中查询）；
    `kb/api/admin_curated_qa.py` CRUD + `/review`。
  - **FR-08-08 知识盲区报告**（81f3ba3）：`kb/governance/knowledge_gaps.py`（最新答案为拒答或无答案
    的提问按 text_hash 聚合，min_count/limit/时间范围过滤；原文未留存则 sample_question=null）；
    `GET /admin/knowledge-gaps`。
- 最新提交 f3e4f77 补齐新增文件 ruff 与 `docs/progress.md`。
- 已推送至 `origin/master` 的历史止于 ead3985；本轮 6 个 feat 提交与 ck-save 仍在本地（未 push）。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 单篇重跑复用普通 `index_ref` 的"内容未变跳过" | 重跑语义要求强制重新切分索引；已加 `force=True` 参数，同步路径保持默认跳过 |
| 重跑/反馈/精选问答用独立进程内状态 | 服务需无状态、多副本共享；全部落 PostgreSQL（或注入 repository 以便单测） |
| 反馈处理直接改表不改 schema | 原表缺 assigned_to/resolution_note/updated_at；按 AGENTS 用迁移 0004 追加而非改 schema.sql |
| 系统监控 GPU 不可用时返回 0% | 会伪造指标；改为 `{"available": false, "reason": ...}` 显式声明 |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35 的结论在 `.kb/decisions.md`。）

## 3. 卡住的决策

| 编号 | 问题 | 在等谁 |
| --- | --- | --- |
| A-19 | 真实备份系统/桶策略/凭据与非生产验收环境 | 用户/客户基础设施 |
| E-3 | 备份轮转周期具体取值 | 客户基础设施 + 合规 |
| A-15 | 主体级 `raw_object` 按主体重写原文能力 | 产品/合规 |
| Q-16 | 重排模型与 Top-K 默认值，需真实评测基线 | 算法 |

## 4. 下一步

```bash
# 1. 如需同步远程（含本轮 7 个提交）
git push origin master

# 2. 可选下一步：统一管理面 ASGI 入口（把各 create_*_app 组合到同一路由）
.venv/bin/pytest -m "not integration" -q
```

- 剩余候选：管理面统一入口；FR-08-09 冲突检测报告（P2）；精选问答接入问答主链路
  （当前只有管理与 `CuratedQaService.match` 查询接口，未在 `ChatService.ask` 中优先命中）；
  FR-04-17 真实基线测量受 Q-16 阻塞。
- 管理面各 `create_*_app`（sources/documents/retrieval/content_safety/privacy/
  feedback/curated_qa/usage/monitor/gaps）尚未统一挂载；本轮新增接口均为独立 ASGI app。

## 5. 本次会话未解决的疑问

- 迁移 0004 已在本机 `docker compose` 的 postgres 上执行；其他环境需 `make migrate` 或手动应用。
- `mypy` 尚未对新增文件跑全量；`ruff check` 已对全部新增/改动文件通过。
