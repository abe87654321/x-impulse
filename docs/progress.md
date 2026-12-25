# 开发进度 / Development Progress

> 更新于 **2026-12-23**，锚点提交 `d02c3c9`（`master`，本次进度更新提交后领先该锚点 1 个提交，属预期）。
> 本文件是面向人的进度总览；交接细节见 `.kb/checkpoint.md`，决策台账见 `.kb/decisions.md`。
> 需求编号与优先级以 `docs/prd.md` 为准。

## 一、总体状态

| 项 | 现状 |
| --- | --- |
| 单元测试 | `526 passed, 2 skipped`（无需数据库） |
| 集成测试 | `71 passed`（需要 `make up`：PostgreSQL 17.12 + Qdrant） |
| 前端 | `web/`（React + TS + Vite + Tailwind + 自建设计系统）：员工门户、管理后台 P0、坐席侧边栏；Vitest 7 + Playwright E2E 14 |
| 数据库 | 36 张表（`schema.sql` + 迁移 `0002_service_settings.sql`、`0003_query_cache.sql`、`0004_feedback_workflow.sql`、`0005_eval_runs.sql`、`0006_source_authorization.sql`、`0007_human_intervention.sql`、`0008_query_traces.sql`、`0009_online_review.sql`、`0010_user_favorites.sql`） |
| 覆盖率 | 组合覆盖率 **88%**（单测 + 集成；`coverage>=7.4` 已入 dev 依赖） |
| 类型 / Lint | `mypy kb` 144 文件 0 error；`ruff check .` 全绿 |
| 开发环境 | `docker-compose.yml` 用 `postgres:17-alpine`、宿主机端口 **5433**（5432 被本机 OpenFoundry 占用）；`.codegraph/` 已忽略，本地 codegraph MCP 索引可用 |
| 文档 | TD-01（v1.1）、TD-02（v1.1）、TD-03（v1.2）、TD-04 检索与重排设计（v1.0）、FR-12-04 删除设计、deployment 部署清单 |

## 二、按模块进度

### 已完成

| 模块 | 覆盖需求 | 说明 |
| --- | --- | --- |
| 数据库与迁移 | TD-01 | `schema.sql` + `migrations/0002`~`0010` 共 36 表；规范化规则 `norm-v1`；部署自检 `python -m kb.deploy_check` |
| 身份与权限 | TD-03 / FR-06 | 权限求值纯函数（deny 优先、断开继承）、组展开、委派有效性；测试向量 31 条通过 |
| 连接器与同步 | TD-02 / FR-01 | 连接器契约 11 条；本地文件夹连接器；全量/增量/删除传播；游标与 `sync_runs` |
| 解析与索引 | FR-02/03 | 文本解析、规范化、切分（字符锚点）、向量化与向量库（Memory/Qdrant）、chunk 版本 |
| 检索链路 | FR-04-01 ~ FR-04-14a、FR-04-16、FR-04-17 | 见下表 |
| 生成与引用 | FR-05 | 流式生成、逐句引用绑定（P0 校验）、无依据拒答；抽取式 / OpenAI 兼容生成器 |
| 合规删除链路 | FR-12-04 | 文档级贯穿式删除（十处）、主体删除 T-1/T-2、抑制清单、删除证明、加密擦除、KMS/Vault、S3 原文存储（含版本/Object Lock 硬化）、备份轮转与设置、保留期清除 CLI |
| 生成式 AI 合规 | FR-14-01/02/04/05/06/07/08/09 | 可配置禁答话题（命中拒答 + security 审计 `forbidden_topic_blocked`）；AIGC 标识可配置（ask/stream 追加）；拦截申诉接口 `/v1/interception-appeals` 写审计；知识源授权依据/使用范围字段（`sources.authorization_basis`/`usage_scope`，管理面可维护，未登记时 `IndexingPipeline` 抛 `SourceUnauthorizedError` 阻断入库）；管理面 `/admin/compliance/*`；备案适用性判定与材料输出 `/admin/compliance/filing`；人工干预 `/admin/intervention/*`（答案下架记录 + 紧急停用问答关键词，命中拒答 `qa_disabled`）；答案可解释回放 `GET /admin/answers/{id}/explain`（问题/答案/引用快照/审计事件） |
| 可观测性 | FR-15-01~08 | 结构化日志必含字段 schema；全链路 trace 落 `query_traces`（rewrite/retrieve_generate/persist + 检索内部 cache_lookup/bm25_vector_recall/fusion/permission_revalidate/rerank 与 generation/citation_binding span）与 OTLP 导出（`/admin/traces/{id}`）；Prometheus 指标；可配置安全告警；删除链路可观测（`/admin/deletion/observability`）；运营视角看板（`/admin/operations/dashboard`：空答率/低置信占比/点踩率/检索失败 Top-N/知识盲区）；SLO 目标与燃尽（`/admin/observability/slo`）；向量库健康（`/admin/observability/vector-health`） |
| 评测与质量运营 | FR-10 | 评测集管理（强制 PII 脱敏）、自动评测（命中/引用正确/幻觉/拒答率）、回归对比、分场景报表、坏例归因、点踩反馈转评测集、评测集版本；线上抽检（可配比例确定性抽样 + 人工评分 `/admin/review`，迁移 `0009_online_review.sql`）；迁移 `0005_eval_runs.sql` |
| 审计与隐私 | FR-09 / FR-12-16 | 审计哈希链、PII 字段加密、提问原文默认不留存；管理面留存开关 + 开启/关闭独立审计 |
| 治理与安全 | FR-16 / FR-05-14 | 分层限流、抽取检测、计量、敏感词与处理策略（脱敏/拒答/告警）；索引侧资源隔离策略（批处理窗口/查询预留容量，`/admin/settings/resource-isolation`）与运行时门禁（并发租约/查询负载保护） |
| API 层 / 用户端 | FR-07（部分） | `/health`、`/metrics`、Web 门户 `/` 与 `/portal`（响应式/中英切换/历史/收藏/Markdown 导出）；`/v1/ask`、`/v1/ask/stream`、`/v1/feedback`、`/v1/interception-appeals`；开放检索 `/v1/retrieval`；答案与引用查询/分享权限 `/v1/answers/{id}`；IM webhook `/v1/channels/{wecom|dingtalk|slack}/webhook`（可配主动回推 sender）；服务端收藏与历史 `/v1/favorites`、`/v1/history`（门户已接服务端 API）；渠道 webhook 可选签名校验（WeCom/DingTalk/Slack，环境变量配置密钥）；坐席侧边栏 `/sidebar`；会话导出 `/v1/sessions/{id}/export`（Markdown/可打印 HTML）；`/v1/retrieval/diagnostics`（+ 单页 UI） |
| 管理面 API / UI | FR-08-01~12 | 统一管理面 ASGI 入口；知识源 CRUD；文档浏览/chunk 查看/一键屏蔽/单篇重跑；检索参数在线调优 + 灰度发布 + 单页配置页；术语表管理；敏感词管理；反馈处理闭环；精选问答管理（已接入问答主链路）；用量分析看板；系统监控；知识盲区报告；冲突检测报告 |

### 检索链路（FR-04）明细

| 需求 | 状态 | 实现位置 |
| --- | --- | --- |
| FR-04-01 查询理解 | ✅ | `kb/retrieval/query_understanding.py`（意图、中文相对时间归一化、指代消解；规则确定性） |
| FR-04-02 查询改写 | ✅ | `kb/retrieval/query_rewrite.py`（最近 10 轮追问改写；`history` 由调用方或显式留存提供） |
| FR-04-03 查询扩展 | ✅ | `kb/retrieval/query_expansion.py`（术语表可来自环境变量或管理面 `retrieval.term_glossary`） |
| FR-04-04 并行混合召回 | ✅ | 词法 + 向量两路；代码为顺序 `await`（结果等价，已记为已知边界） |
| FR-04-05 融合 | ✅ | `kb/retrieval/fusion.py`，默认 weighted、bm25 0.65 / vector 0.35 |
| FR-04-06 元数据过滤 | ✅ | `MetadataFilter`（部门/类型/时间/有效期）下推 |
| FR-04-07 权限过滤 | ✅ | 召回阶段下推 + 二次校验（I-3），缓存命中也二次校验 |
| FR-04-08 重排 | ✅ | 证据驱动条件启用（`decide_rerank`），默认关闭 |
| FR-04-09 相关性阈值 | ✅ | `min_score` |
| FR-04-10 时效性加权 | ✅ | 同分按 `source_updated_at` 降序 |
| FR-04-11 权威度加权 | ✅ | 管理员标记 `authoritative_doc_ids`，`score += authority_weight` |
| FR-04-12 检索诊断 | ✅ | `RetrievalTrace` + `/v1/retrieval/diagnostics` + 单页面板 UI |
| FR-04-13 参数在线调优 | ✅ | `service_settings` 覆盖 + 每请求生效 + 缓存键含配置指纹 + 灰度分桶 |
| FR-04-14a 检索缓存 | ✅ | 内存/Postgres（`query_cache` + 反向映射）；跨用户召回边界见 A-14 |
| FR-04-16 受众过滤 | ✅ | `deployment_profiles.audience_filter` |
| FR-04-17 双深度召回基线 | ✅ 工具/接口 | `kb/retrieval/evaluation.py`；真实基线测量受 **Q-16**（客户评测集）阻塞 |

### 未完成 / 部分完成

| 项 | 状态 | 备注 |
| --- | --- | --- |
| FR-04-01/02/03 语义质量 | ⚠️ 规则实现 | 查询理解/改写/扩展为确定性规则，未接 LLM 语义理解 |
| FR-14-10 未成年人与特殊场景 | ⏸ P2 | 需求未给具体策略，按用户要求暂不做 |
| FR-07 真实渠道凭据联调 | ⚠️ 工具就绪 | webhook 解析/签名校验/主动回推 sender 与 `kb/channel_smoke.py` 已实现；真实平台凭据需客户提供后联调 |
| 浏览器 E2E | ✅ 基础覆盖 | 门户首页历史/收藏渲染 + 门户/侧边栏点击提问交互已用 Chromium headless 验证；真实业务数据与更多交互未覆盖 |
| 管理面各单页 UI | ✅ Phase 1 | 新增独立前端工程 `web/`：门户 `/portal`、管理后台 `/console`（概览/知识源/文档/反馈/用量/系统监控）、坐席侧边栏 `/embed/sidebar`；剩余管理面页面待 Phase 2 接入。旧内嵌页面暂时保留兼容 |

## 二·五、前端重建（Phase 0 + Phase 1，2026-12-24）

- 独立前端工程 `web/`：React 19 + TypeScript + Vite + Tailwind v4 + 自建设计系统（Button/Form/Card/StatusPill/DataTable/Modal/Drawer/Toast/Empty/Error/Skeleton）。
- 员工门户 `/portal`：流式问答（SSE）、逐句引用卡片、拒答/429/401/错误态、历史、收藏、反馈、会话导出、中英切换、响应式。
- 管理后台 `/console`：统一布局与角色感知导航；概览、知识源管理（CRUD/下架）、文档管理（上传/详情/chunks/重跑/屏蔽）、反馈处理（分配/解决/wontfix）、用量分析（筛选/KPI/图表）、系统监控（健康/队列/延迟/CPU/GPU，30s 自动刷新）。
- 坐席侧边栏 `/embed/sidebar`：独立轻量入口，流式回答与引用。
- 后端最小配套：`GET /v1/me`、`kb/api/frontend.py` 静态托管/SPA 回退/组合层、`/v1/history` 增加 `session_id`、可选 `lang` 答案语言支持、`scripts/demo_web_server.py`、`scripts/demo_identity_proxy.py`、`deploy/nginx/demo.conf`。
- 修复审计 PII 误判：随机 hex 的 query_id/answer_id 中连续 16–19 位数字会被当成银行卡号，导致无加密配置时审计写入失败、提问返回 `internal_error`（`kb/compliance/pii.py` 数字类规则改为字母数字边界；新增回归测试）。
- 编辑后重传修复：文档变短/重切分导致旧 chunk 被删除时，先置空 `citations.chunk_id`（保留快照，R-11）再删除，避免 `citations_chunk_id_fkey` 导致 500。
- 检索/回答质量修复：BM25 排序加入 CJK 二元组（`lexical_terms`，不改 `tokenize` 契约）；抽取式生成器改为挑与问题最相关的行并带上下文，不再拼接整 chunks；空召回不写缓存；上传/重编辑后清理租户检索缓存（共享同一 QueryCache 实例）。
- 手动上传文档（FR-01-07）：`POST /admin/documents/upload`（txt/md/markdown，≤2MB，绑定已有知识源且要求已登记授权依据；复用解析/规范化/切分/索引流水线），文档管理页新增「上传文档」入口。
- 修复流式引用绑定 bug：引用标记被逐字 token 拆成 `[` / `1` / `]` 时丢句导致误拒答（`kb/generation/citations.py` + 回归测试）。
- 测试：`pytest -m "not integration"` 526 passed；前端 Vitest 7 passed；Playwright E2E 14 passed；`ruff check .`、`mypy kb`、`npm run lint/typecheck/build` 全绿。
- CI 新增 `web` 与 `web-e2e` job；`docs/deployment.md` 增加前端构建、托管与网关身份契约。

## 三、本轮（2026-12-23）新增

- 检索装配：`build_hybrid_retrieval_service_from_env` 接入 `KB_QUERY_CACHE` 与重排器
- TD-04 检索设计补齐（FR-04-05 / FR-04-17 / FR-04-08 条目）
- FR-04-01 查询理解、FR-04-02 查询改写、FR-04-03 查询扩展
- FR-04-10 时效性加权、FR-04-11 权威度加权、FR-04-13 参数在线调优（含灰度发布与配置页）
- FR-04-12 检索诊断（trace、接口、单页面板）
- FR-08-04 术语表管理、FR-08-11 生成参数在线配置
- FR-12-16 提问原文留存管理面开关 + 独立审计；FR-05-10 服务端会话记忆
- FR-08-01 知识源管理；FR-08-02/08-03 文档浏览与一键屏蔽
- FR-08-05 敏感词管理 + FR-05-14 敏感内容管控
- FR-08-02 单篇重跑（`DocumentRerunner` + `/admin/documents/{id}/rerun`）
- FR-08-07 反馈处理（提交 + 管理面查看/分配专家/解决/wontfix + 审计；迁移 0004）
- FR-08-10 用量分析看板（时间/部门/场景聚合 + 单页 UI）
- FR-08-12 系统监控（健康/队列积压/CPU-GPU/响应耗时）
- FR-08-06 精选问答管理（CRUD/审核/失效时间/命中过滤）
- FR-08-08 知识盲区报告（高频无答案问题按哈希聚合）
- 统一管理面 ASGI 入口（`compose_admin_apps` + `create_admin_app` + `build_admin_app_from_env`）
- FR-08-09 冲突检测报告（极性/数值规则检测 + `/admin/conflicts`）
- FR-08-06 精选问答接入 `ChatService.ask/ask_stream` 主链路（命中跳过检索生成）
- 统一管理面导航页 `/admin` 与 `/admin/ui`
- FR-10 评测与质量运营（评测集管理/自动评测/回归对比/分场景/坏例归因/反馈转评测集/版本）
- FR-15-03/05 可观测性：Prometheus `/metrics` + 阈值可配安全告警
- FR-14-04/06/08 生成式 AI 合规：禁答话题 + AIGC 标识 + 拦截申诉留痕
- FR-14-09 模型行为可解释：答案全链路回放接口
- FR-14-05 知识源授权依据/使用范围记录与未授权入库阻断（迁移 0006）
- FR-14-07 人工干预：答案下架记录 + 紧急停用某类问答（迁移 0007）
- FR-14-01/02 备案适用性判定辅助与备案材料输出（部署形态/公众条件/模型/语料来源/安全措施）
- FR-15-01/02 结构化日志 schema + 全链路 trace（迁移 0008 `query_traces` + OTLP 导出）
- FR-15-04 删除链路可观测 API + 抑制清单命中审计
- FR-15-06 运营视角看板；FR-15-07 SLO/错误预算燃尽；FR-15-08 向量库健康探测
- FR-10-04 线上抽检（按比例抽样 + 人工评审评分，迁移 0009）
- FR-15-02 检索内部细粒度 span（cache/recall/fusion/revalidate/rerank 与 generation/citation_binding）
- FR-07 用户端与渠道（部分）：Web 门户、开放检索/引用查询分享权限、WeCom/钉钉/Slack webhook 适配
- FR-07 剩余增强：服务端收藏/历史（迁移 0010）、侧边栏组件、IM 主动回推 sender、会话导出 Markdown/HTML
- 渠道 webhook 签名校验（WeCom/DingTalk/Slack）与门户接服务端历史/收藏
- FR-16-05 索引侧资源隔离策略（批处理窗口 + 查询预留容量，IndexingPipeline gate）
- 补齐 user_favorites / 会话导出 / 运营看板 Postgres 集成测试
- FR-16-05 运行时门禁（RuntimeIndexingGate 并发租约/查询容量探测/lease 释放）
- 渠道本地 HTTP 传输测试 + 冒烟工具 `kb/channel_smoke.py` + 门户 Chromium 浏览器 E2E
- 覆盖率工具接入（组合覆盖率 88%）与部署自检 `kb/deploy_check.py` + `docs/deployment.md`
- FR-16-05 多副本共享并发租约 `PostgresSlotLeaseBackend`（advisory lock）
- 门户/侧边栏 Chromium 点击交互 E2E（真实点击提问并断言回答/引用渲染）

## 四、卡点与已知问题

**外部阻塞**

- **Q-16**：重排模型与 Top-K 默认值、FR-04-17 真实基线需客户评测集
- **A-19 / E-3**：真实备份系统/桶策略/凭据；备份轮转周期取值
- **A-15**：主体级 `raw_object` 按主体重写原文能力

**已知边界**

- 两路召回为顺序 `await`（`HybridRecallBackend.search`）；BM25 在应用层打分，候选上限 5000（A-15）
- 管理面统一入口已提供（`build_admin_app_from_env`），但各单页 UI 仍为静态 HTML，身份栏手填请求头
- 留存开关默认关闭；开启后原文才落库
- FR-16-05 多副本并发租约 `PostgresSlotLeaseBackend` 每个租约占用一条数据库连接直到释放；查询侧容量以 load_per_core*100 近似
- 浏览器 E2E 依赖本机 `~/.cache/ms-playwright` Chromium 与 Node，缺失时跳过

**代码/环境小债**

- `mypy kb` 全量通过（144 源文件，0 error）
- `ruff check .` 全量通过（含既有测试 import 排序已修复）
- 组合覆盖率 88%；新增模块覆盖以单测 + 集成测试验证
- 本机未装 `psql` 客户端，`make schema-check` 在宿主 shell 失败（可用 `docker exec x-impulse-postgres-1 psql ...` 验证表数 36）
- 生产升级需应用迁移 `0004`~`0010`，并运行 `DATABASE_URL=... python -m kb.deploy_check`

## 五、下一步候选（按建议顺序）

1. Q-16 评测集到位后：标定融合权重、测双深度基线、决定是否启用重排
2. 客户提供真实渠道凭据后按 `docs/deployment.md` 用 `python -m kb.channel_smoke --send` 联调
3. FR-14-10 特殊场景（P2）按 PRD 优先级确认后再开；其余 Phase 2/3 预留项待定
