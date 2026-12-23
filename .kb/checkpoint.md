# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T05:57:49+00:00 |
| HEAD | `1526adc340c3`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净（写本文件时仅 `.kb/checkpoint.md` 未提交） |
| 单元测试 | 实跑：`416 passed, 2 skipped, 42 deselected`（1.01s，无需数据库） |
| 集成测试 | 实跑：`42 passed, 418 deselected`（25.31s，`make up` 后） |

## 1. 手头这一步

- **FR-08-04 术语表管理**（GREEN 8152a68）：`retrieval.term_glossary` 持久化于
  `service_settings`（`RetrievalSettingsService.glossary_for`），管理 API 可维护；
  `ChatService(retrieval_settings=...)` 每请求读取，修改即时生效。
- **FR-12-16 显式留存开关 + FR-05-10 服务端会话记忆**（GREEN 30b244c）：
  `KB_RETAIN_RAW_QUESTIONS=true` 时落 `raw_text`/`rewritten_text` 并自动加载最近 10 轮历史；
  默认关闭；审计 query payload 记 `raw_retained`。
- **FR-08-11 灰度发布 + 可视化配置页**（GREEN b752cc8）：
  `RetrievalSettingsService.update(..., rollout_percent=1..99)` 写入 `retrieval.staged`；
  `config_for`/`glossary_for` 按 `sha256(tenant\x00cohort_key)%100 < percent` 分桶
  （`HybridRetrievalService`/`ChatService` 传 `ctx.principal.id`，无主体不进灰度）；
  `promote`/`discard`；`SettingsStore` 增加 `delete`；管理 API 增加 GET 返回 `staged`、
  PUT `rollout_percent`、POST `promote`/`discard`、`GET /admin/settings/retrieval/ui` 单页 HTML
  （参数 + 术语表 + 灰度操作）。TD-04 同步 §2·5。
- **FR-04-12 诊断可视化面板 UI**（GREEN 50612a8）：`GET /v1/retrieval/diagnostics/ui` 单页 HTML，
  输入 principal/channel/tenant/问题/历史后调用诊断接口，渲染查询理解/改写、两路召回明细与得分、
  融合候选、拒绝计数、重排前后顺序与最终结果。TD-04 §1·7/§7 同步。
- **FR-12-16 管理面留存开关 + 独立审计**（GREEN 4d786d1）：
  `kb/governance/privacy_settings.py::PrivacySettingsService`（`privacy.retain_raw_questions` 存
  `service_settings`，默认关；未设置时回退环境变量）+ `kb/api/admin_privacy.py`
  `GET/PUT /admin/settings/privacy`（角色鉴权、agent 禁止 PUT）；开启/关闭动作写独立审计事件
  `category=admin` / `action=retain_raw_questions_enabled|disabled`（仅状态变化时）；
  `ChatService(privacy_settings=...)` 每请求按租户读取，`build_chat_service_from_env` 已注入。
  TD-04 §1·6/§7 同步。
- **FR-08-11 生成参数在线配置**（GREEN f2ae588）：
  `kb/generation/params.py`（`GenerationParams(temperature, max_tokens)` + ContextVar 作用域）；
  `RetrievalSettingsService` 新增 `generation.temperature`（0..2）/`generation.max_tokens`（正整数）
  与 `generation_params_for(tenant, cohort_key=...)`（复用灰度分桶）；
  `ChatService.ask/ask_stream` 每请求解析并用作用域包裹生成调用（含流式）；
  `OpenAICompatibleGenerator` 写 payload（默认仍 temperature=0 且不传 max_tokens）；
  配置页新增 temperature/max_tokens 输入。TD-04 §2·5 同步。
- **FR-08-01 知识源管理**（GREEN f098fa3）：
  `kb/ingestion/source_registry.py::PostgresSourceRegistry`（create/list/get/update/delete；
  校验 source_type/sync_policy/audience/trust_tier/sync_interval_sec；默认 audience=internal_only；
  重复 ID 抛 `SourceAlreadyExistsError`；有文档时删除抛 `SourceInUseError` 因外键 RESTRICT）；
  `kb/api/admin_sources.py` `create_admin_sources_app`：`GET/POST /admin/sources`、
  `GET/PUT/DELETE /admin/sources/{id}`（knowledge_admin/system_admin 可写，security_auditor 等可读，
  agent 写操作 403，404/409/400 状态码映射）。
- **FR-08-02/08-03 文档管理浏览与一键屏蔽**（GREEN 0e0aca3）：
  `kb/indexing/document_admin.py::DocumentAdminService`（list_documents 支持 source_id/status/分页、
  get_document 含 chunks 解析结果、takedown_document/takedown_source：置 `status='taken_down'` +
  删除向量库文档 + 按 chunk_id 失效检索缓存；不存在抛 `DocumentNotFoundError`）；
  `kb/api/admin_documents.py`：`GET /admin/documents`、`GET /admin/documents/{id}`、
  `POST /admin/documents/{id}/takedown`、`POST /admin/sources/{source_id}/takedown`
  （角色与 agent 限制同上）；`HybridRecallBackend._vector` 补 `status == 'indexed'` 过滤。
  FR-08-02 的“单篇重跑”暂未实现（重跑需重新从连接器拉取文档，见剩余候选）。
- 新增面向人的进度总览 `docs/progress.md`（并登记到 `SETUP.md` 文档清单）；交接/决策仍分别以
  `.kb/checkpoint.md` / `.kb/decisions.md` 为准。
- **FR-08-05 敏感词管理 + FR-05-14 敏感内容管控**（GREEN 683b665）：
  `kb/generation/content_policy.py`（`ContentRule` + `apply_content_policy` /
  `apply_sentence_policy`：redact 替换为 `***`、refuse 拒答且清引用、alert 保留并记录命中，大小写不敏感）；
  `kb/governance/content_safety.py::ContentSafetyService`（`content_safety.rules` 设置持久化、校验、角色鉴权）；
  `kb/api/admin_content_safety.py` `GET/PUT /admin/settings/content-safety`（agent PUT 403）；
  `ChatService` 每请求读取规则并应用于 `ask`（整段）与 `ask_stream`（逐句，拒答命中中断并落拒答答案），
  审计 answer payload 记 `sensitive_hits`；`build_chat_service_from_env` 注入。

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
| 默认落问题原文以支持多轮改写 | 违反 FR-12-16 默认不留存；改为显式 `KB_RETAIN_RAW_QUESTIONS=true` 开关，默认仅用调用方 `history` |
| 灰度发布直接改生效值或随机采样（不稳定） | 同一主体在灰度期间行为会抖动；改为按 `sha256(tenant+principal)%100` 稳定分桶 + `retrieval.staged` 暂存、promote/discard |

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
# 1. 推送（1526adc + 本 ck-save；git push* 为 ask）
git push origin master
```

- 剩余候选（需先与用户确认）：
  1. FR-08 管理后台其余项：FR-08-02 的“单篇重跑”、FR-08-07 反馈处理、FR-08-10 用量分析看板、
     FR-08-12 系统监控、FR-08-06 精选问答管理、FR-08-08 知识盲区报告。
  2. FR-04-17 真实基线测量与重排启用决策需客户评测集（Q-16 阻塞）。
  3. 其他 FR 模块缺口——按用户优先级选择。

## 5. 本次会话未解决的疑问

- `mypy kb/retrieval/pg_adapters.py` 报既有错误：`kb.retrieval.retriever` 未显式导出 `QueryCache`（非本次引入）。
- `ruff check .` 有 3 条既有的 import 排序错误（`tests/contract/helpers.py`、`tests/contract/test_connector.py`、
  `tests/permission/test_vectors.py`），均非本次改动文件。
- 本机未装 `psql` 客户端，`make schema-check` 会在宿主 shell 失败；用
  `docker exec x-impulse-postgres-1 psql -U kb -d kb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"`
  验证得 31，与 TD-01 一致。
- `mypy kb/retrieval/retriever.py` 有 2 条既有 rerank 类型错误（非最近一轮引入），改动该文件前决定是否一并修。
