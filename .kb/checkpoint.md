# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T04:49:25+00:00 |
| HEAD | `1b5030f5f82e`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净（写本文件时仅 `.kb/checkpoint.md` 未提交） |
| 单元测试 | 实跑：`365 passed, 2 skipped, 28 deselected`（1.14s，无需数据库） |
| 集成测试 | 实跑：`28 passed, 367 deselected`（17.82s，`make up` 后） |

## 1. 手头这一步

按顺序完成检索链路剩余三个 P0 缺口（均按 ECC intent-driven + TDD：RED 测试提交 → GREEN 实现提交）：

- **FR-04-01 查询理解**（RED 6758308 → GREEN 81d5bb7）：
  `kb/retrieval/query_understanding.py::understand_query(question, *, now, history=())`：
  意图分类（fact/procedure/comparison/enumeration/chitchat/other）、中文相对时间归一化
  （`YYYY-MM-DD` / `YYYY-MM-DD~YYYY-MM-DD`）、基于历史的指代消解；`ChatService.ask/ask_stream`
  先理解再交给 AnswerService，`queries` 行写 `lang`/`intent_class`（`raw_text`/`rewritten_text`
  保持 NULL），`ChatService(clock=...)` 可注入时钟。
- **FR-04-02 查询改写**（RED f632a31 → GREEN b51bbe5）：
  `kb/retrieval/query_rewrite.py::rewrite_query(question, *, history=())`：追问特征（那/那么/还有/
  另外/换成 开头或 呢 结尾）结合上一轮主题词与问句后缀改写；只取最近 `MAX_HISTORY_TURNS=10` 轮；
  `ChatService.ask/ask_stream` 增加 `history` 参数；HTTP `/v1/ask`、`/v1/ask/stream` 接受可选
  `history: string[]`。会话历史由调用方传入（不落库原文）。
- **FR-04-12 检索诊断**（RED 74ff2c9 → GREEN 1b5030f）：
  `kb/retrieval/diagnostics.py`（`RetrievalTrace` / `diagnose_retrieval`）；
  `Retriever.retrieve_with_trace` / `HybridRetrievalService.retrieve_with_trace` 收集两路召回明细、
  融合得分、二次校验拒绝计数、重排前后排序；`POST /v1/retrieval/diagnostics` 回放查询理解/改写+检索；
  `create_app(service, retrieval=...)` / `build_app_from_env(answers, retrieval=...)` 装配；未注入返回 503。
- TD-04 新增 §1·5、§1·6、§1·7 并更新边界清单。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| T-1 主体删除整篇删除 `raw_object` | 会连带删除同一原文中其他主体的合法内容；按主体重写 PDF/Office 未实现，故主体级 raw 继续 SKIPPED（A-29） |
| 在 `raw_store.py` 顶层 import `kb.compliance.backup_s3` | 触发 `indexing.deletion → raw_store → compliance.__init__ → erasure` 循环导入；改为 TYPE_CHECKING + 函数内延迟导入 |
| 无设置时用 `BackupPolicy` 推荐默认值构造轮转 | 会把「推荐默认」当成「已接入」，删除证明误报 LOGICAL_DONE；改为必须显式配置 `backup_system`（A-35） |
| S3 `delete_prefix` 只做普通 DeleteObjects | 版本控制与 Object Lock 会让删除假成功；改为版本删除 + Object Lock 拒绝 + 中止 multipart（A-33） |
| 保留期清除放在进程内 sleep 轮询 | 违反连接器/调度器职责划分；改为外部调度器调用的 `kb.retention` CLI（A-32） |
| 诊断 trace 输出二次校验被拒的 chunk_id/doc_id | 被拒候选属于无权内容，暴露 ID 会泄露其存在；改为只输出拒绝计数 |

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
# 1. 推送（6758308..1b5030f 共 6 个提交 + 本 ck-save；git push* 为 ask）
git push origin master
```

- 检索 P0 剩余候选（需先与用户确认）：
  1. P1：FR-04-03 查询扩展（企业术语表）、FR-04-10 时效加权、FR-04-11 权威度加权、FR-04-13 参数在线调优。
  2. FR-04-12 可视化前端面板 UI（当前交付 JSON 数据面与 `/v1/retrieval/diagnostics` 接口）。
  3. 服务端持久化会话记忆需先实现 FR-12-16 的显式留存开启机制（当前 history 由调用方提供）。
  4. FR-04-17 真实基线测量与重排启用决策需客户评测集（Q-16 阻塞）。

## 5. 本次会话未解决的疑问

- `mypy kb/retrieval/pg_adapters.py` 报既有错误：`kb.retrieval.retriever` 未显式导出 `QueryCache`（非本次引入）。
- `ruff check .` 有 3 条既有的 import 排序错误（`tests/contract/helpers.py`、`tests/contract/test_connector.py`、
  `tests/permission/test_vectors.py`），均非本次改动文件。
- 本机未装 `psql` 客户端，`make schema-check` 会在宿主 shell 失败；用
  `docker exec x-impulse-postgres-1 psql -U kb -d kb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"`
  验证得 31，与 TD-01 一致。
- `mypy kb/retrieval/retriever.py` 有 2 条既有 rerank 类型错误（非最近一轮引入），改动该文件前决定是否一并修。
