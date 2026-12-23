# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T01:45:02+00:00 |
| HEAD | `1233c3d4cefd`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净（写本文件时仅 `.kb/checkpoint.md` 未提交） |
| 单元测试 | 实跑：`325 passed, 2 skipped, 24 deselected`（0.75s，无需数据库） |

## 1. 手头这一步

- **目标**：在 `kb/assembly.py` 补检索服务装配，让 `KB_QUERY_CACHE=postgres` 真正进入检索路径（目前 `HybridRetrievalService` 未显式注入时仍默认 `InMemoryQueryCache`）
- **验收**：`make test-unit` 全绿；PostgresQueryCache 集成测试需先应用 `migrations/0003_query_cache.sql`（`make up` 会自动 migrate）
- **进度**：本次会话无开发，仅三件事：
  1. `.gitignore` 加入 `.codegraph/`（提交 `1233c3d`，尚未推送）
  2. 建了 codegraph 本地索引（150 文件 / 3049 节点，`.codegraph/` 已被忽略），MCP 可用
  3. 确认远端已同步到 `a316b1a`——上一检查点的"待补推 business/ 与文档提交"已由用户手动完成
  未推送提交仅 `1233c3d` + 本 ck-save 提交。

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
# 1. 推送（仅 1233c3d + 本 ck-save 两个提交未推；opencode.json 里 git push 是 deny，须在终端手动跑；ssh 已认证通过）
git push origin master

# 2. 起数据库与向量库并应用迁移（集成测试前置）
make up

# 3. 确认集成环境
DATABASE_URL=postgresql://kb:dev@localhost/kb .venv/bin/pytest -m integration -q

# 4. 开始实现：kb/assembly.py 检索服务装配（见第 1 节）
```

改动前先读：`kb/assembly.py`、`kb/retrieval/pg_adapters.py`、`kb/retrieval/cache.py`。

## 5. 本次会话未解决的疑问

- `mypy kb/retrieval/retriever.py` 有 2 条既有 rerank 类型错误（非最近一轮引入），改动该文件前决定是否一并修。
- 本机未配全局 git `user.name`/`user.email`，只在本仓库设了 local 配置；本机再 `git init` 新仓库会提交失败。
- 本机 `.venv` 已建（dev 组，不含 ML 组）；docker 服务未启动，集成测试未跑。
- 承自 10-28 检查点（可从 `git log -p .kb/checkpoint.md` 找回原文）：TD-01/TD-02/TD-03 尚未同步 PRD v1.7 的 **FR-04-17 双深度召回基线**与**融合权重默认取向**，无对应技术设计条目。做检索链路（开发顺序第 6 步）前需要补；本次的 assembly 装配只是第 6 步的一小块，不阻塞它。
