# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T04:34:29+00:00 |
| HEAD | `2040e671545d`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净（写本文件时仅 `.kb/checkpoint.md` 未提交） |
| 单元测试 | 实跑：`329 passed, 2 skipped, 25 deselected`（0.78s，无需数据库） |
| 集成测试 | 实跑：`25 passed, 331 deselected`（15.24s，`make up` 后） |

## 1. 手头这一步

- **已完成（3f4972b）**：补 TD-04 检索与重排技术设计（`docs/td-04-retrieval-design.md`），
  覆盖 PRD v1.7/v1.8 缺口的 **FR-04-05 融合权重默认取向（偏 BM25）**与 **FR-04-17 双深度召回基线
  （recall@10 / recall@50）**及 FR-04-08 重排条件启用判据；同步 TD-01/TD-03 上游 PRD v1.8 与交叉引用，
  AGENTS.md / SETUP.md 文档路由表加入 TD-04。
- **已完成（2040e67）**：`build_hybrid_retrieval_service_from_env` 接 `build_reranker_from_env`：
  `KB_RERANK_ENABLED` 为总开关——开启时注入重排器并把 `RetrievalConfig.rerank_enabled` 拉起
  （config 未传入时一并构造并读 `audience_allowlist`）；未开启不注入，显式要求重排器却缺失由构造报错。
  新增 3 条单测（`tests/test_assembly.py`）。
- **开发环境**：本机 docker compose 已是 `postgres:17-alpine` @ 5433（5432 被 OpenFoundry 占用）；
  `make up` 起 postgres 17.12 + qdrant，0002/0003 迁移已应用，表数 31。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| T-1 主体删除整篇删除 `raw_object` | 会连带删除同一原文中其他主体的合法内容；按主体重写 PDF/Office 未实现，故主体级 raw 继续 SKIPPED（A-29） |
| 在 `raw_store.py` 顶层 import `kb.compliance.backup_s3` | 触发 `indexing.deletion → raw_store → compliance.__init__ → erasure` 循环导入；改为 TYPE_CHECKING + 函数内延迟导入 |
| 无设置时用 `BackupPolicy` 推荐默认值构造轮转 | 会把「推荐默认」当成「已接入」，删除证明误报 LOGICAL_DONE；改为必须显式配置 `backup_system`（A-35） |
| S3 `delete_prefix` 只做普通 DeleteObjects | 版本控制与 Object Lock 会让删除假成功；改为版本删除 + Object Lock 拒绝 + 中止 multipart（A-33） |
| 保留期清除放在进程内 sleep 轮询 | 违反连接器/调度器职责划分；改为外部调度器调用的 `kb.retention` CLI（A-32） |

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
# 1. 推送（3f4972b、2040e67 + 本 ck-save 提交未推；git push* 已从 deny 改为 ask，经确认可推）
git push origin master
```

- 检索相关交付已完成一轮；剩余候选（需先与用户确认）：
  1. 检索链路 P0 缺口：**FR-04-01 查询理解**、**FR-04-02 查询改写**、**FR-04-12 检索诊断面板**（均未实现）；
     P1：FR-04-03 查询扩展、FR-04-10 时效加权、FR-04-11 权威度加权、FR-04-13 参数在线调优。
  2. FR-04-17 真实基线测量与重排启用决策需客户评测集（Q-16 阻塞）。
  3. 两路召回当前在 `HybridRecallBackend.search` 中顺序 `await`（PRD FR-04-04 写"并行"；结果一致，
     如需严格并行可改 `asyncio.gather`，已在 TD-04 §7 记为已知边界）。

## 5. 本次会话未解决的疑问

- `mypy kb/retrieval/pg_adapters.py` 报既有错误：`kb.retrieval.retriever` 未显式导出 `QueryCache`（非本次引入）。
- `ruff check .` 有 3 条既有的 import 排序错误（`tests/contract/helpers.py`、`tests/contract/test_connector.py`、
  `tests/permission/test_vectors.py`），均非本次改动文件。
- 本机未装 `psql` 客户端，`make schema-check` 会在宿主 shell 失败；用
  `docker exec x-impulse-postgres-1 psql -U kb -d kb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"`
  验证得 31，与 TD-01 一致。
- `mypy kb/retrieval/retriever.py` 有 2 条既有 rerank 类型错误（非最近一轮引入），改动该文件前决定是否一并修。
