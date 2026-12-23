# TD-04 检索与重排设计 / Retrieval & Rerank Design

| 项 | 内容 |
| --- | --- |
| 编号 | TD-04 |
| 版本 | v1.0 |
| 上游 | PRD v1.8 FR-04-01/02/03、FR-04-04~13、FR-04-14a、FR-04-16、FR-04-17 · FR-05-10 · FR-08-04 · FR-08-11 · FR-12-16 · TD-01 §6 · TD-03 §5 · 决策 A-14 / A-17 / A-36 |
| 目标读者 | **编码 agent** |
| 安全等级 | 召回阶段过滤与缓存命中后的二次校验受 I-3 / FR-04-07 约束，标注「必须/禁止」的条目不可协商 |

> 本文档补 PRD v1.7 的两项技术设计缺口：**FR-04-05 融合权重的默认取向**与 **FR-04-17 双深度召回基线**（以及以它为唯一判据的 FR-04-08 重排条件启用）。时效加权 / 权威度加权 / 参数在线调优（FR-04-10/11/13）见对应条目。

---

## 1. 流水线总览 / Pipeline Overview

```
query, ctx
  → 权限预过滤：memberships → allowed_doc_ids（TD-03 §5）
  → RecallFilter{tenant_id, allowed_doc_ids, audience_allowlist, metadata}
  → 两路召回：词法（BM25 近似，SQL 下推）+ 向量（向量库过滤下推）   -- FR-04-04/07/16
  → fuse() 融合                                                     -- FR-04-05
  → min_score 阈值过滤                                              -- FR-04-09
  → 缓存读写（只存 chunk_id 候选）                                  -- FR-04-14a
  → 实时权限二次校验（R-1/R-2/R-3）                                 -- FR-06-03
  → 可选重排（按证据启用）                                          -- FR-04-08
  → Top-K
```

---

## 1·5. 查询理解 / Query Understanding（FR-04-01）

实现：`kb/retrieval/query_understanding.py::understand_query(question, *, now, history=())`，
**纯函数、确定性规则**（不依赖模型；调用方显式传入 `now`，模块内不读系统时钟）。

```python
@dataclass(frozen=True)
class QueryUnderstanding:
    original: str
    normalized: str                       # 时间归一化 + 指代消解后的查询
    intent: IntentClass                   # fact|procedure|comparison|enumeration|chitchat|other
    lang: str                             # zh|en|und
    time_expressions: tuple[ResolvedTime, ...]
```

- **意图识别**：`chitchat`（纯问候/致谢）优先；`comparison`（对比/区别/差异/…）；
  `procedure`（怎么/如何/步骤/流程/…）；`enumeration`（哪些/列出/清单/…）；其余非空问题为
  `fact`；空串为 `other`。
- **时间归一化**：相对时间替换为绝对日期 `YYYY-MM-DD` 或区间 `YYYY-MM-DD~YYYY-MM-DD`
  （含今日共 N 天的 `最近 N 天`；`本月/上月/本周` 按自然月/周一至周日）。支持：
  今天/昨天/前天/明天/后天/本周/这周/上周/本月/这个月/上月/上个月/今年/去年/明年、
  `最近N天|周|个月|年`、`N天|周|个月|年前`。无法解析的串保持原样。
- **指代消解**：提供 `history` 时取末项，剥离问句后缀得到主题词；当前问题命中
  它/它们/这个/那个/这项/那项/前者/后者时替换首个命中。无 history 或上一轮无主题时不猜。
  时间归一化先于指代消解（`这个月` 等不会被误当指代）。
- **集成（ChatService）**：`ask` / `ask_stream` 先调 `understand_query(question, now=)`，
  把 `normalized` 交给 `AnswerService`；`queries` 行写 `lang` / `intent_class` 匿名特征，
  `raw_text` / `rewritten_text` 默认保持 NULL（FR-09-01 × FR-12-16）。审计仍用原问题哈希。

---

## 1·6. 查询改写 / Query Rewrite（FR-04-02）

实现：`kb/retrieval/query_rewrite.py::rewrite_query(question, *, history=())`，
纯函数、确定性规则；会话上下文由调用方显式传入，**默认不落库原文**（FR-12-16）。

```python
@dataclass(frozen=True)
class QueryRewrite:
    original: str
    rewritten: str
    is_follow_up: bool

def rewrite_query(question: str, *, history: Sequence[str] = ()) -> QueryRewrite: ...
```

- **只改写追问**：以 `那/那么/还有/另外/换成` 开头，或以 `呢` 结尾（忽略尾部标点）。
  独立问题原样返回（`is_follow_up=False`）。
- **改写规则**：取上一轮（`history[-1]`）经 `split_question` 得到的主题词与问句后缀；
  当前问句剥掉开头连接词后得到 fragment：`国际差旅` / `国际差旅的` → 组合成
  `<fragment>的<上一轮主题><问句后缀>`。当前问句自带问句后缀时优先用它，否则用上一轮后缀。
  示例：history `["我们的报销标准是什么？"]` + `"那国际差旅呢"` → `"国际差旅的报销标准是什么"`。
- **历史窗口**：只取最近 `MAX_HISTORY_TURNS = 10` 轮（FR-05-10 的 10 轮记忆下限）。
- **不猜**：上一轮没有可剥离的问句主题词（如 `"你好"`）时不改写，`is_follow_up=False`。
- **集成**：`ChatService.ask` / `ask_stream` 接受可选 `history`（调用方提供的用户历史提问，
  最近 10 轮）；顺序为 `understand_query(..., history=history)` → `rewrite_query(...)`，
  传给 `AnswerService` 的是 `rewritten`。HTTP `POST /v1/ask`、`/v1/ask/stream` 的 JSON
  body 可带可选 `history: string[]`（非法类型按 `invalid_request` 400）。`queries.raw_text` /
  `rewritten_text` 默认保持 NULL（FR-12-16），审计仍用原问题哈希。
- **服务端会话记忆（FR-05-10 × FR-12-16）**：默认不落原文（`queries.raw_text` /
  `rewritten_text` 为 NULL，历史由调用方 `history` 提供）。显式开启后：
  ① `queries.raw_text` 记原问题、`rewritten_text` 记最终检索查询；
  ② `ChatService` 在请求未传 `history` 时从 `queries` 加载同租户/会话/主体的最近 10 轮
  `raw_text`（升序）作为改写上下文；③ 审计 query payload 记 `raw_retained` 标志（仍不记原文）。
- **留存开关管理面（FR-12-16）**：`kb/governance/privacy_settings.py::PrivacySettingsService`
  + `kb/api/admin_privacy.py`：`GET/PUT /admin/settings/privacy`（body
  `{"retain_raw_questions": bool}`，角色鉴权与 agent 禁止 PUT 同其他管理 API）。
  设置键 `privacy.retain_raw_questions` 存于 `service_settings`；`ChatService(privacy_settings=...)`
  每请求按租户读取，未设置时回退部署环境变量 `KB_RETAIN_RAW_QUESTIONS`（默认关，非法值报错）。
  **开启/关闭动作本身**写入独立审计事件（`category=admin`，
  `action=retain_raw_questions_enabled|disabled`，仅状态变化时记录）。

---

## 1·7. 检索诊断 / Retrieval Diagnostics（FR-04-12）

实现：`kb/retrieval/diagnostics.py`；`Retriever.retrieve_with_trace` /
`HybridRetrievalService.retrieve_with_trace` 在一次检索中收集 `RetrievalTrace`，
`diagnose_retrieval(service, ctx, question, *, now, history=(), k=None)` 把查询理解/改写与
检索各段拼成可回放的 JSON 结构。

- **Trace 内容**（`RetrievalTrace`）：`query`（实际检索用的改写后查询）、`cache_hit`、
  `fusion`（strategy / bm25_weight / vector_weight）、`bm25` 与 `vector` 两路召回明细
  （chunk_id / doc_id / score）、`fused`（融合后候选与得分）、`revalidation_rejected`
  （二次校验拒绝**计数**）、`rerank`（enabled + before/after 排序 chunk_id）、`results`。
- **安全**：Trace 只含召回阶段已按权限过滤的候选；二次校验被拒的候选只计数、**不暴露 ID**；
  不记录 chunk 正文与问题原文（原文只在接口响应当次返回，不落库）。
- **接口**：`POST /v1/retrieval/diagnostics`（需 `x-principal-id`；body 同 `/v1/ask`，
  可带可选 `history: string[]`）。返回 `{"query": {...理解/改写...}, "retrieval": {...trace...}}`。
  未注入检索服务时返回 503 `diagnostics_unavailable`。
  装配：`create_app(service, retrieval=...)`；`build_app_from_env(answers, retrieval=...)`。
- **缓存命中时**：`cache_hit=true`，两路明细为空（未重新召回），`fused` 为缓存候选。
- **诊断面板 UI**：`GET /v1/retrieval/diagnostics/ui` 返回无外部依赖的单页 HTML，填写
  principal/channel/tenant/问题/历史后调用诊断接口，渲染查询理解与改写结果、两路召回明细与得分、
  融合候选、二次校验拒绝计数、重排前后顺序与最终结果。

---

## 1·8. 查询扩展 / Query Expansion（FR-04-03）

实现：`kb/retrieval/query_expansion.py`（纯函数）；术语表由部署环境配置：

- `KB_TERM_GLOSSARY`：内联 JSON（`{"报销": ["费用报销", "reimbursement"]}`）
- `KB_TERM_GLOSSARY_FILE`：JSON 文件路径（与内联二选一；同时配置或非法 JSON 直接报错）
- 都未配置 → 空术语表（不扩展）。

`expand_query(question, glossary)`：按术语表顺序匹配（大小写不敏感；中文子串），命中术语后把
其同义词追加到查询尾部（空格分隔），已在问句或已追加的同义词不重复追加；返回
`QueryExpansion(original, expanded, matched_terms, added_terms)`。

集成：`ChatService(glossary=...)`（组合根 `build_chat_service_from_env` 从环境读取），
在查询改写之后、调用 `AnswerService` 之前执行；扩展后的文本只用于本次检索，不落库。

---

## 2. 召回与融合 / Recall & Fusion

### 2.1 召回阶段过滤（FR-04-07 / FR-04-16）

**必须**在召回阶段过滤，禁止先召回后遮蔽（I-3）。

```python
@dataclass(frozen=True)
class RecallFilter:
    tenant_id: str
    allowed_doc_ids: frozenset[str]      # 由 TD-03 §5 的求值结果物化
    audience_allowlist: frozenset[str]   # 来自 deployment_profiles.audience_filter
    metadata: MetadataFilter = MetadataFilter()
```

- 两路召回都必须应用同一个 `RecallFilter`：词法腿把 `allowed_doc_ids` / `audience` / 元数据条件
  下推 SQL（并固定 `d.status = 'indexed'`）；向量腿把 `allowed_doc_ids` 与 `audience_allowlist`
  下推向量库，回表后再用元数据条件收敛。
- **受众规则不得硬编码**：`audience_allowlist` 从 `deployment_profiles.audience_filter` 读取
  （TD-01 §1）；租户未配置部署档案时直接报错，不猜默认值。
- `MetadataFilter`（FR-04-06）：`departments` / `doc_types` / `updated_after` /
  `exclude_expired_at`，空集合或 `None` 表示不过滤。`signature()` 给出稳定指纹用于缓存键，
  **不包含任何权限信息**。
- `RecallFilter.allows(record)` 还会校验 `tenant_id`、`status == 'indexed'` 与受众白名单，
  用于缓存命中后的收敛。

### 2.2 融合（FR-04-05）

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `fusion` | `"weighted"` | 可选 `"weighted"` 或 `"rrf"` |
| `bm25_weight` | `0.65` | 稀疏腿权重 |
| `vector_weight` | `0.35` | 稠密腿权重 |
| `rrf_k` | `60` | 仅 RRF 使用 |

> **默认取向必须偏向 BM25 一侧**（PRD FR-04-05 / 附录 E · EV-1：企业内部语料上稀疏腿通常更强）。
> **禁止**改回「向量为主、关键词为辅」的行业惯例默认值（如 α=0.75 偏稠密）。
> 实际权重**必须在客户自有评测集上标定后写入交付方案**；默认值只是安全起点，不是结论。
> 权重一律从 `RetrievalConfig` 读取，不得在业务代码里硬编码。

- **weighted（默认）**：每条腿按腿内最大值归一化（`score / max`，`max <= 0` 时该腿贡献为 0）
  后加权求和；同一 chunk 在两路出现时分数相加，按总分降序。
- **rrf**：`weight / (rrf_k + rank)`，`rank` 从 1 起；同一 chunk 两路贡献相加。
- 融合后丢弃 `score < min_score` 的候选（FR-04-09，默认 `0.0`）；无证据进入生成层的拒答路径。
- **同分排序（FR-04-10）**：`fuse` 对最终候选按 `(score 降序, source_updated_at 降序)` 排序，
  即同等（分数相同）相关度下更新时间更近的排前；`source_updated_at` 为 NULL 的排最后。
- **权威度加权（FR-04-11）**：`RetrievalConfig.authority_weight`（默认 `0.2`，不得为负）与
  `authoritative_doc_ids`（管理员标记的 `doc_id` 集合）；`fuse` 对命中集合的候选
  `score += authority_weight` 后再排序。管理员通过管理面设置 `retrieval.authoritative_doc_ids`
  （`service_settings` 持久化，`GET/PUT /admin/settings/retrieval`，写权限同设置项角色；
  agent 禁止执行 PUT）标记；检索每次请求读取，修改后即时生效。

---

## 2·5. 参数在线调优 / Admin Settings（FR-04-13，含 FR-04-11）

实现：`kb/governance/retrieval_settings.py`（`RetrievalSettingsService` /
`apply_retrieval_overrides`）与 `kb/api/admin_retrieval.py`。覆盖值持久化在 `service_settings`
（只存管理员显式覆盖的值，带 `version` / `updated_by`）。

| setting_key | `RetrievalConfig` 字段 | 取值 |
| --- | --- | --- |
| `retrieval.fusion` | `fusion` | `weighted` / `rrf` |
| `retrieval.bm25_weight` | `bm25_weight` | 数值 ≥ 0（与 vector_weight 之和 > 0） |
| `retrieval.vector_weight` | `vector_weight` | 数值 ≥ 0 |
| `retrieval.top_k` | `top_k` | 正整数 |
| `retrieval.min_score` | `min_score` | 数值 ≥ 0 |
| `retrieval.authoritative_doc_ids` | `authoritative_doc_ids` | 非空字符串列表（去重排序） |
| `retrieval.term_glossary` | （FR-08-04，不属 `RetrievalConfig`） | 术语 → 同义词列表 的 JSON 对象 |
| `generation.temperature` | `GenerationParams.temperature` | 数值 0..2（默认 0） |
| `generation.max_tokens` | `GenerationParams.max_tokens` | 正整数（未设置则不传） |

- **即时生效**：`HybridRetrievalService` 每次检索调用 `settings.config_for(tenant, base)` 合并
  覆盖值并传给 `Retriever`（`config=` 参数）；无重启。`build_hybrid_retrieval_service_from_env`
  默认注入 `RetrievalSettingsService(PostgresSettingsStore(dsn))`。
- **缓存一致性**：检索缓存键包含 `RetrievalConfig.cache_signature()`
  （fusion/权重/rrf_k/min_score/authority_weight/authoritative_doc_ids），
  调参后不会误命中旧参数下的候选。
- **术语表管理（FR-08-04）**：`retrieval.term_glossary` 持久化在 `service_settings`；
  `RetrievalSettingsService.glossary_for(tenant, default)` 读库返回 `Glossary`（无覆盖时回退环境
  术语表）。`ChatService(retrieval_settings=...)` 每请求解析术语表，组合根
  `build_chat_service_from_env` 注入 `PostgresSettingsStore`，管理员修改后即时生效。
- **管理 API**：`create_admin_retrieval_app(service)` 提供
  `GET /admin/settings/retrieval`（返回 `values` 与 `staged`）、
  `PUT /admin/settings/retrieval`（body `{"updates": {...}, "rollout_percent": 100}`）、
  `POST /admin/settings/retrieval/promote`、`POST /admin/settings/retrieval/discard`。
  身份取 `x-principal-id` + `x-roles` + `x-tenant-id`；写角色沿用
  设置项默认（system_admin / implementation_consultant），读角色 system_admin /
  security_auditor / implementation_consultant；`x-actor-type: agent` 的写操作返回 403
  （A-13 / NG-4）；未知键或非法值返回 400。
- **灰度发布**：`rollout_percent` 取 1~99 时更新写入 `retrieval.staged`
  `{"percent": N, "values": {...}}`，不直接改生效值；`rollout_percent=100` 直接写入生效覆盖。
  `config_for` / `glossary_for` 接收 `cohort_key`（调用方传 `ctx.principal.id`），
  按 `sha256(tenant_id \x00 cohort_key)` 稳定分桶到 0..99，`< percent` 命中灰度值、否则用现有生效值；
  无 `cohort_key`（如匿名）不进灰度。`promote` 把灰度值写入生效键并清除 staged；`discard` 丢弃。
- **生成参数（FR-08-11）**：`kb/generation/params.py::GenerationParams(temperature, max_tokens)`；
  由 `RetrievalSettingsService.generation_params_for(tenant, cohort_key=...)` 读取（同样支持灰度分桶）。
  `ChatService` 每请求解析后用 ContextVar 作用域包裹生成调用（含流式），
  `OpenAICompatibleGenerator` 读取当前参数写入 `/chat/completions` payload；
  未配置时保持默认 `temperature=0` 且不传 `max_tokens`。
- **可视化配置页**：`GET /admin/settings/retrieval/ui` 返回无外部依赖的单页 HTML，
  可填写 principal/roles/tenant 并在页面上读写检索参数、生成参数（temperature/max_tokens）、
  术语表、`rollout_percent`、发布/丢弃灰度
  （页面本身不鉴权，所有数据操作走上述带请求头的 API）。

---

## 3. 检索缓存（FR-04-14a / A-14 / A-36）

- **缓存内容**：`cache_key = sha256(tenant_id \0 query \0 metadata_signature)` → 召回候选
  `chunk_id` 列表。**只放召回候选，绝不放已过滤结果，不按用户权限分区**（N-6 推迟 14b）。
- **命中后必须走完整二次校验**（I-3 / FR-06-03）：`get_chunks` 取回记录 → 按当前请求的
  `RecallFilter` 收敛 → 实时权限二次校验（R-1 不可省略；R-2 被拒候选不计入 k，继续看下一个）。
- **写入时机**：召回 + 融合之后、二次校验之前——缓存的是未过滤候选；若由权限更宽的用户填充，
  权限更窄的用户命中同一查询时可能少召回，**不会越权**（A-14 已接受）。
- **定点失效**：删除链路（FR-12-04 位置 4）按 `chunk_id` 调 `invalidate_chunk(tenant_id, chunk_id)`。
- **接口**：`QueryCache` 为 async 协议，`get` / `put` / `invalidate_chunk` / `clear` **全部显式带
  `tenant_id`**，避免跨租户失效。

| 实现 | 适用 | 存储 |
| --- | --- | --- |
| `InMemoryQueryCache` | 单进程开发（默认） | 进程内字典 + 反向映射 |
| `PostgresQueryCache` | 跨副本共享（生产必须注入） | `query_cache` + `query_cache_chunks`（迁移 0003，TD-01 §12） |

- **装配**：`KB_QUERY_CACHE=memory`（默认）或 `postgres`，由 `build_query_cache_from_env` 选择；
  组合根 `build_hybrid_retrieval_service_from_env` 负责把它注入 `HybridRetrievalService`。
  检索路径与删除链路共用同一个环境配置入口，不得一处 postgres、一处 memory。

---

## 4. 重排（FR-04-08 / FR-04-17 / A-17）

- **默认关闭**：`RetrievalConfig.rerank_enabled = False`。`rerank_enabled=True` 但未注入
  `Reranker` 时构造直接 `ValueError`，不静默无重排。
- **只重排已通过权限二次校验的候选**，避免无权内容进入模型上下文。
- **候选深度**：`rerank_top_k` 默认 50；启用时 `fetch_k = max(top_k, rerank_top_k)`，否则
  `fetch_k = top_k`；召回深度 `limit = max(fetch_k * overfetch, fetch_k)`，`overfetch` 默认 3。
- **启用判据**（唯一依据是 FR-04-17 的实测结果）：

```python
def decide_rerank(
    baseline_off: RetrievalBaseline,
    baseline_on: RetrievalBaseline | None,     # 开启重排后的同集对照
    *,
    min_gap: float = 0.05,
    min_gain: float = 0.0,
) -> RerankDecision:
    # 判定顺序固定，不可颠倒：
    # 1) baseline_off.gap < min_gap            → 不启用（gap_below_threshold）
    # 2) baseline_on is None                   → 不启用（rerank_comparison_missing）
    # 3) baseline_on.recall_small - baseline_off.recall_small <= min_gain
    #                                          → 不启用（no_measurable_gain）
    # 4) 否则                                   → 启用（measured_gain）
```

- **不得以「业界标准做法」为由默认开启**。开启后 recall@10 无实测提升时必须**以关闭状态交付**。
- 重排器经 `build_reranker_from_env` 装配（`KB_RERANK_ENABLED` / `KB_RERANKER` /
  `KB_RERANK_MODEL` / `KB_RERANK_DEVICE`）；未显式开启返回 `None`，开启但配置不全直接报错。
- 组合根 `build_hybrid_retrieval_service_from_env` 以 `KB_RERANK_ENABLED` 为重排总开关：
  开启时注入重排器并保证 `RetrievalConfig.rerank_enabled=True`（未传入 config 时一并构造）；
  未开启时不注入，调用方显式 `rerank_enabled=True` 时由构造报错，不静默无重排。
- 重排模型与 Top-K 的具体默认值仍挂起 **Q-16**（需真实评测基线）。

---

## 5. 双深度召回基线（FR-04-17）

在同一评测集上**同时**测量 `recall@10` 与 `recall@50`：

```python
async def evaluate_baseline(
    retriever, cases, ctx, *, k_small: int = 10, k_large: int = 50
) -> RetrievalBaseline:
    # 每个 case 以 k = k_large 调一次检索：
    #   hit_small += 1  若 expected_chunk_ids ∩ top_k_small 非空
    #   hit_large += 1  若 expected_chunk_ids ∩ top_k_large 非空
    # recall = hits / case_count；gap = recall_large - recall_small
```

- **评测集来源**：`eval_sets` / `eval_cases`（TD-01 §6），`load_eval_cases(tenant_id, set_id)`；
  入集前强制脱敏由 `ck_eval_redacted` 保证（FR-10-07）。
- **两个用途**：
  1. **重排决策的唯一依据**：`gap` 大说明「召回到了但排不上去」，重排可能有益；`gap` 小说明
     瓶颈在召回本身，重排无用甚至有害。
  2. **知识库漂移的监测基准**，须纳入 FR-10-03 回归对比（每个版本重复测量同一基线）。
- **基线不落库**（A-17）：schema 已冻结，不新增表；基线以 `RetrievalBaseline.to_json()`
  输出，交给 FR-10-03 回归报告归档。
- **阻塞项**：真实基线与重排启用结论需要客户自有评测集（Q-16）。没有客户评测集时不得给出
  「重排已启用」的结论。

---

## 6. 装配与配置 / Assembly & Config

组合根：`kb.assembly.build_hybrid_retrieval_service_from_env(*, dsn=None, tenant_id="default",
collection=None, config=None, environ=None)`

- `Database(dsn or dsn_from_env())`
- 向量库：`build_vector_store_from_env` → `KB_VECTOR_STORE`（`memory` 默认 / `qdrant`）；
  `KB_QDRANT_URL` 默认 `http://localhost:6333`
- 嵌入器：`build_embedder_from_env` → `KB_EMBEDDER` 必填（`hashing` 仅开发/测试；
  `sentence-transformers` 生产，`KB_EMBEDDING_MODEL` 必填）
- 集合名：`collection` 参数 > `KB_COLLECTION` > `"kb_chunks"`
- 缓存：`build_query_cache_from_env` → `KB_QUERY_CACHE`（`memory` 默认 / `postgres`）
- 重排：`build_reranker_from_env` → `KB_RERANK_ENABLED`（默认关）/ `KB_RERANKER` /
  `KB_RERANK_MODEL` / `KB_RERANK_DEVICE`；开启时同步把 `config.rerank_enabled` 拉起
- `config` 未传入时，`audience_allowlist` 由 `load_audience_allowlist(db, tenant_id)` 从
  `deployment_profiles` 读取；读取失败即报错。
- 未知枚举值一律 `ValueError`，不静默回退。

---

## 7. 已知边界 / Known Boundaries

- **BM25 是近似实现**：在应用层对候选语料打分，候选上限 `_BM25_CORPUS_LIMIT = 5000`，
  不是倒排索引；百万级语料需改倒排表或 `tsvector` + 中文分词（A-15）。
- **两路召回当前在代码中顺序 `await`**（结果一样进入同一 `HybridRecall` 融合）；若需严格并行
  可改 `asyncio.gather`，不改变融合语义。
- **缓存不按权限分区**（FR-04-14b 按 N-6 推迟，Q-17 待定）。
- FR-08-11 的生成参数目前暴露 `temperature` 与 `max_tokens` 两项（模型选择/端点仍由部署环境变量决定）。
- 查询理解与改写为确定性规则实现，不含 LLM 语义理解；意图类别当前只作匿名特征记录，
  不改变答案路径。
- 会话历史默认由调用方随请求提供（不落库原文）；显式开启留存（管理面开关或环境变量
  `KB_RETAIN_RAW_QUESTIONS=true`）后服务端落原文并自动加载最近 10 轮历史（见 §1·6）。
- 诊断面板是无外部依赖的单页 HTML（`/v1/retrieval/diagnostics/ui`），回放走同一诊断接口；
  身份为输入框手填请求头（与 `/admin/settings/retrieval/ui` 同一边界），无独立前端工程。

---

## 8. 交叉引用 / Cross-references

| 本文档 | 上游 |
| --- | --- |
| §2 召回阶段过滤 | FR-04-07、I-3、TD-03 §5 |
| §2 受众过滤 | FR-04-16、TD-01 §1 `deployment_profiles` |
| §2 融合默认取向 | FR-04-05、PRD 附录 E · EV-1 |
| §3 检索缓存 | FR-04-14a、A-14、A-36、迁移 `0003_query_cache.sql` |
| §4 重排条件启用 | FR-04-08、A-17、Q-16 |
| §5 双深度召回基线 | FR-04-17、TD-01 §6 `eval_sets`/`eval_cases`、FR-10-03 |
| §6 阈值 | FR-04-09 |
| 权限求值算法 | TD-03 §3 / §3.5 / §5 |
