# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T04:59:49+00:00 |
| HEAD | `cfce6aa5bb28`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净（写本文件时仅 `.kb/checkpoint.md` 未提交） |
| 单元测试 | 实跑：`386 passed, 2 skipped, 30 deselected`（0.94s，无需数据库） |
| 集成测试 | 实跑：`30 passed, 388 deselected`（18.87s，`make up` 后） |

## 1. 手头这一步

按顺序完成检索链路剩余 P1 四项（均按 ECC intent-driven + TDD：RED 测试 → GREEN 实现提交）：

- **FR-04-03 查询扩展**（RED 00ee8f8 → GREEN e9c8937）：
  `kb/retrieval/query_expansion.py`（`Glossary` / `parse_glossary_json` / `build_glossary_from_env` /
  `expand_query`）；术语表来自 `KB_TERM_GLOSSARY`（内联 JSON）或 `KB_TERM_GLOSSARY_FILE`；
  `ChatService(glossary=...)` 在改写后扩展查询，`build_chat_service_from_env` 自动装配。
- **FR-04-10 时效性加权**（RED 020c406 → GREEN 80bd372）：
  `fuse` 结果按 `(score 降序, source_updated_at 降序)` 排序，同分时更新时间更近排前；
  无时间戳排最后。
- **FR-04-11 权威度加权**（RED 248b1d3 → GREEN 843186a）：
  `RetrievalConfig.authority_weight`（默认 0.2）+ `authoritative_doc_ids`；`fuse` 对权威文档
  `score += authority_weight`；`kb/governance/retrieval_settings.py` 持久化 `retrieval.authoritative_doc_ids`
  于 `service_settings`；`kb/api/admin_retrieval.py` 提供 `GET/PUT /admin/settings/retrieval`
  （角色鉴权、agent PUT 403）；`HybridRetrievalService(settings=...)` 每请求读取。
- **FR-04-13 参数在线调优**（GREEN cfce6aa）：
  `RetrievalSettingsService` 扩展键 `retrieval.fusion` / `retrieval.bm25_weight` /
  `retrieval.vector_weight` / `retrieval.top_k` / `retrieval.min_score`；`Retriever` 支持每调用
  `config=` 覆盖；缓存键加入 `RetrievalConfig.cache_signature()`（调参不误命中旧缓存）；
  `build_hybrid_retrieval_service_from_env` 注入 `PostgresSettingsStore`；集成测试验证
  `min_score` 修改后即时生效。
- TD-04 同步 §1·8、§2·2 补充、§2·5。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| T-1 主体删除整篇删除 `raw_object` | 会连带删除同一原文中其他主体的合法内容；按主体重写 PDF/Office 未实现，故主体级 raw 继续 SKIPPED（A-29） |
| 在 `raw_store.py` 顶层 import `kb.compliance.backup_s3` | 触发 `indexing.deletion → raw_store → compliance.__init__ → erasure` 循环导入；改为 TYPE_CHECKING + 函数内延迟导入 |
| 无设置时用 `BackupPolicy` 推荐默认值构造轮转 | 会把「推荐默认」当成「已接入」，删除证明误报 LOGICAL_DONE；改为必须显式配置 `backup_system`（A-35） |
| S3 `delete_prefix` 只做普通 DeleteObjects | 版本控制与 Object Lock 会让删除假成功；改为版本删除 + Object Lock 拒绝 + 中止 multipart（A-33） |
| 保留期清除放在进程内 sleep 轮询 | 违反连接器/调度器职责划分；改为外部调度器调用的 `kb.retention` CLI（A-32） |
| 诊断 trace 输出二次校验被拒的 chunk_id/doc_id | 被拒候选属于无权内容，暴露 ID 会泄露其存在；改为只输出拒绝计数 |
| 调参只改内存配置或缓存键不含检索配置 | 多副本/缓存命中下不会即时生效；改为 `service_settings` 持久化 + 每请求读取 + `cache_signature` 进缓存键 |
| `retrieval_settings` 顶层 import 到 `kb.retrieval.models` 与 pg_adapters 互导 | `kb/retrieval/__init__` 触发循环导入；pg_adapters 改为 TYPE_CHECKING 延迟导入 |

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
# 1. 推送（00ee8f8..cfce6aa 共 8 个提交 + 本 ck-save；git push* 为 ask）
git push origin master
```

- 检索 FR-04 范围（01~13、14a、16、17）已完成实现；剩余候选（需先与用户确认）：
  1. 管理面可视化 UI / 灰度发布（FR-08-11）与术语表管理界面（FR-08-04）——当前只有配置入口/API。
  2. FR-04-12 诊断可视化前端面板 UI（当前为 JSON 数据面 + `/v1/retrieval/diagnostics`）。
  3. 服务端持久化会话记忆需先实现 FR-12-16 显式留存机制（当前 `history` 由调用方提供）。
  4. FR-04-17 真实基线测量与重排启用决策需客户评测集（Q-16 阻塞）。
  5. 其他 FR 模块的 P0/P1 缺口（按用户优先级另行选择）。

## 5. 本次会话未解决的疑问

- `mypy kb/retrieval/pg_adapters.py` 报既有错误：`kb.retrieval.retriever` 未显式导出 `QueryCache`（非本次引入）。
- `ruff check .` 有 3 条既有的 import 排序错误（`tests/contract/helpers.py`、`tests/contract/test_connector.py`、
  `tests/permission/test_vectors.py`），均非本次改动文件。
- 本机未装 `psql` 客户端，`make schema-check` 会在宿主 shell 失败；用
  `docker exec x-impulse-postgres-1 psql -U kb -d kb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"`
  验证得 31，与 TD-01 一致。
- `mypy kb/retrieval/retriever.py` 有 2 条既有 rerank 类型错误（非最近一轮引入），改动该文件前决定是否一并修。
