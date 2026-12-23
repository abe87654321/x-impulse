# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T04:23:09+00:00 |
| HEAD | `efbc87c71b70`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净（写本文件时仅 `.kb/checkpoint.md` 未提交） |
| 单元测试 | 实跑：`326 passed, 2 skipped, 25 deselected`（0.81s，无需数据库） |
| 集成测试 | 实跑：`25 passed, 328 deselected`（14.47s，`make up` 后） |

## 1. 手头这一步

- **已完成（efbc87c）**：`kb/assembly.py` 新增 `build_hybrid_retrieval_service_from_env` —— 接入
  `KB_QUERY_CACHE`（memory/postgres）、`KB_VECTOR_STORE`、`KB_EMBEDDER`、`KB_COLLECTION`，
  检索缓存与删除链路现在共用同一配置入口。单元测试 `tests/test_assembly.py` 覆盖 memory/postgres 两分支；
  集成测试 `tests/retrieval/test_hybrid_integration.py` 验证召回结果确实写入 `query_cache` 表。
- **开发环境变更（同一提交）**：宿主机 5432 被 OpenFoundry 的 compose-postgres-1 占用，本机
  docker-compose 改用本地镜像 `postgres:17-alpine`，宿主机端口 **5433**；同步改了 `Makefile`
  （test-int / schema-check）、`kb/database.py` 的 `DEFAULT_DSN`、`tests/test_assembly.py` 的 DSN 常量。
  数据库已 `make up` 并应用 0002/0003 迁移，容器 `x-impulse-postgres-1`、`x-impulse-qdrant-1` 在跑。
- **下一步候选**：检索链路剩余缺口——见第 4、5 节。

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
# 1. 推送（efbc87c + 本 ck-save 提交未推；git push 在 opencode.json 是 deny，须终端手动跑）
git push origin master
```

- 检索装配已交付；后续候选项（需先与用户确认做哪个）：
  1. 补 TD-01/TD-02/TD-03 对 PRD v1.7 **FR-04-17 双深度召回基线**与**融合权重默认取向**的同步——
     做完整检索链路验收前的文档前置（见第 5 节）。
  2. `build_hybrid_retrieval_service_from_env` 尚未接 `build_reranker_from_env`：
     `KB_RERANK_ENABLED` 与 `RetrievalConfig.rerank_enabled` 的装配口径待定（重排默认关闭，开启须同时生效）。

## 5. 本次会话未解决的疑问

- `mypy kb/retrieval/pg_adapters.py` 报既有错误：`kb.retrieval.retriever` 未显式导出 `QueryCache`（非本次引入）。
- `ruff check .` 有 3 条既有的 import 排序错误（`tests/contract/helpers.py`、`tests/contract/test_connector.py`、
  `tests/permission/test_vectors.py`），均非本次改动文件。
- 本机未装 `psql` 客户端，`make schema-check` 会在宿主 shell 失败；用
  `docker exec x-impulse-postgres-1 psql -U kb -d kb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"`
  验证得 31，与 TD-01 一致。
- `mypy kb/retrieval/retriever.py` 有 2 条既有 rerank 类型错误（非最近一轮引入），改动该文件前决定是否一并修。
- 承自 10-28 检查点（可从 `git log -p .kb/checkpoint.md` 找回原文）：TD-01/TD-02/TD-03 尚未同步 PRD v1.7 的
  **FR-04-17 双深度召回基线**与**融合权重默认取向**，无对应技术设计条目。做检索链路验收前需要补。
