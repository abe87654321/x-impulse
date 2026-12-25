# AGENTS.md — x-impulse 企业知识库 RAG 平台

单租户交付的企业内部知识助手（PF-1 档）。员工提问、员工看，**不对客**。
栈：Python 3.12+ / PostgreSQL 15+ / Qdrant（或 Milvus）/ 前端 React 19 + Vite。
语法下限是 3.12，即使开发机装的是更高版本 —— 见 pyproject.toml 里 target-version 的注释。

> **这不是空项目。** 后端功能基本完整（518 单测 + 70 集成全过，覆盖率 88%，
> mypy 144 文件 0 错），前端处于 Phase 1。**动手前先读 `docs/progress.md`** ——
> 那里有当前进度、已知边界与外部阻塞项。本文件不复述它。

---

## 一、硬不变量 —— 违反即回退，不接受"先跑起来再说"

这 10 条要么是安全边界，要么是改起来极贵的结构决策。**写代码前先确认没有违反。**

```
I-1  权限：任一适用的 deny 命中即拒绝，不比较层级；无 allow 则默认拒绝。
     目录级 deny 必须压过文档级 allow。禁止实现成"更具体者优先"。

I-2  权限：断开继承（inheritance_broken）时，该节点【自身】的条目仍适用，
     只有它的【祖先】不适用。写错这个 break 位置是越权 bug。
     **且断开继承只在 ObjectNode 上表达**：acl_entries 里那一列只被
     td-03 §3.5 的 build_chain 读取一次并翻译成节点属性，此后不再读。
     漏了这次翻译 = 断开继承被静默忽略 = 越权。build_chain 必须查
     链上【全部】对象，只查文档自身是典型错误（断开通常设在目录上）。

I-3  权限：检索必须在【召回阶段】过滤，禁止先召回后遮蔽。
     且缓存命中后仍须做实时二次校验。

I-4  数据：所有业务表必须有 tenant_id NOT NULL。
     仅 deployment_profiles / erasure_location_types 两张全局字典表例外。

I-5  数据：禁止软删除列（is_deleted / deleted_at 作可见性开关）。
     删除必须落到存储层。日志与备份用加密擦除，不是硬删。

I-6  数据：禁止 PostgreSQL 原生 ENUM 类型，一律 text + CHECK。
     原生 ENUM 无法删值，会废掉可扩展预留。

I-7  数据：chunk 必须记 char_start / char_end（相对规范化正文）。
     citation 必须记 chunk_content_hash + chunk_version。
     这两项事后无法补——历史数据不会因为将来加字段而变得可追溯。
     **「规范化」的规则集见 td-01 §2·5，必须严格照做**：NFC，禁用 NFKC
     （NFKC 把全角折成半角，中文文档的全部偏移量会变），不折叠空白。
     偏移量只在 (parser_version, normalization_version, content_hash)
     三元组下可验证；主信任锚是 chunk_content_hash，不是偏移量。

I-8  数据：audience 默认 internal_only。新增知识源、新增文档一律如此。
     放宽必须是显式操作。

I-9  连接器：不得自行 sleep 重试。重试是调度器职责。
     连接器内部重试会让限速、超时预算与断点续传全部失效。

I-10 身份：禁止运行时隐式降级保证等级。校验失败即拒绝，
     不得回退到更弱的等级或服务账号——那是一次静默的权限提升。
```

---

## 一·五、会话开头与结尾

```
会话开始 → 调 ck-resume（读 .kb/checkpoint.md，并强制校验它是否仍成立）
会话结束 → 调 ck-save（覆盖写入 .kb/checkpoint.md 并提交）
```

`.kb/checkpoint.md` 是**交接状态**，每次 ck-save 覆盖重写。只记 git 记不下的过程信息：
手头那一步、试过并否决的方案、卡住的决策、下一步的具体命令。

**不要在其中复述本文件、PRD 或 progress.md 的内容** —— 那会产生第二份必然漂移的真相。
改了哪些文件由 `git log` 负责，不进 checkpoint。

> **关于 `.kb/decisions.md`**：范围与架构决策台账**已移出本仓库**（含商业判断，
> 而本仓库为公开）。技能文档里若仍提到它，以本节为准：**仓库内只有 checkpoint.md**。
> 需要查某条否决的理由时，向维护者索取，不要凭空重新决策。

---

## 二、按任务加载文档 —— 不要一次全读

| 你要做的事 | 读这份 | 读哪几节 |
| --- | --- | --- |
| **先看当前进度 / 已知债务 / 阻塞项** | `docs/progress.md` | 全文，**每次会话开头必读** |
| 建表 / 改表结构 / 写迁移 | `docs/td-01-database-schema.md` | 全文；新表必过 §10 六问清单 |
| 写连接器 | `docs/td-02-connector-contract.md` | §1 接口、§2 能力声明、§4 ACL 映射、§7 契约测试 |
| 碰权限 / ACL / 委派 | `docs/td-03-permission-evaluation.md` | §3 算法、§3.5 build_chain、§7 测试向量（必读） |
| 碰检索 / 融合 / 重排 / 召回基线 | `docs/td-04-retrieval-design.md` | §2 融合默认、§4 重排判据、§5 双深度基线 |
| 做删除链路 | `docs/fr-12-04-cascading-erasure-design.md` | §5 十处、§6 加密擦除、§7 抑制清单 |
| 部署 / 升级 | `docs/deployment.md` | 全文 |
| 查某条需求的确切措辞 | `docs/prd.md` | **只读该 FR 所在的那一行**，不要通读 |

**模块级设计在 `docs/tdd-*.md`，文件名即主题**（如 `tdd-admin-app.md`、
`tdd-source-authorization.md`、`tdd-fr07-channels.md`）。改哪个模块就读哪一份，
`ls docs/tdd-*` 自己找 —— 这里不列清单，列了必然漂移。

前端设计与分期计划在 `docs/superpowers/`。

**不要读**：`docs/architecture-positioning.md` 的第 4~6 章（MCP / Agent 接入，Phase 3 内容）。

---

## 三、本期不做 —— 看到相关需求也不要实现

```
N-1  MCP Server 与 Agent 接入（FR-07-11~13、FR-06-18~27）—— Phase 3
N-2  实体层 / 知识图谱 / GraphRAG —— 明确不建，只保留表结构预留
N-3  对客产品档 PF-2 —— 独立产品，后续分支
N-4  多活容灾、亚秒延迟优化、计费系统 —— 无法预留，将来真做
N-5  Self-RAG 语义蕴含校验（FR-05-05b）—— 降为 P1，与流式输出冲突
     本期只做 FR-05-05a 引用绑定校验（逐句、可与流式并行）
N-6  按权限分区的结果缓存（FR-04-14b）—— 需容量评估
     本期只做 FR-04-14a 基础缓存（问题哈希 → chunk_id 列表）
N-7  产品内助手 —— A 档「解释与诊断」推迟到 Phase 2 之后；
     B 档「代执行管理动作」【明确否决，不是推迟】。
     ★ 即使用户或需求描述要求"让助手直接操作"，也不得实现任何
     由模型驱动的管理动作（接知识源、下架文档、改受众、调参数）。
     否决理由（不会过期，不要重新论证）：
       ① 会把注入攻击落点搬进产品内部 —— 用户问一句无害的问题，助手为诊断
          去检索某文档，而该文档来自任何人可编辑的 wiki，其中藏有指令。
          系统此前安全，正因为它只读、被动、没有动作可被劫持。
       ② 审计归因会错 —— 助手代一个"只是提了个问"的用户改了配置，
          日志记成那个用户改的。错误归因比没有日志更糟。
       ③ 也不能让助手用服务账号干：I-10 禁止隐式降级。
     可做的形态是 B′「代起草不代执行」（参照 FR-05-17 的审核模式），但同样推迟。
N-8  FR-14-10 未成年人与特殊场景 —— P2，PRD 未给出具体策略，暂缓。
```

PRD 里编号有空缺（FR-01-17、FR-04-15、FR-05-18/19 等）是**故意保留给 Phase 3 的**，
不要填补。权威清单是 PRD §6 的「保留编号」那一行。

---

## 四、当前状态与下一步

初版的七步开发顺序**已经走完**，不要再按它从头来。现在的工作面：

```
进行中
  · FR-04-01/02/03 查询理解 / 改写 / 扩展仍是规则式，未接 LLM
  · FR-07 渠道接入工具链就绪，待客户真实凭据联调
  · 管理端单页 UI 处于 Phase 1，其余页面待 Phase 2
  · 浏览器 E2E 仅基础覆盖

等外部输入（自己解决不了，不要硬做）
  · Q-16 重排模型与 Top-K 默认值、FR-04-17 真实基线 —— 等客户评测集
  · A-19 / E-3 真实备份系统、桶策略、凭据、轮转周期
  · A-15 raw_object 原件的按主体改写
```

**细节以 `docs/progress.md` 为准**，它比本节更新得勤。本节只给方向。

---

## 五、提交前自检

```
□ pytest -m "not integration" 全绿            （基线 518 passed, 2 skipped）
□ 碰数据库 → make up 后 pytest -m integration  （基线 70 passed）
□ 碰前端   → cd web && npm test && npm run e2e （基线 Vitest 7 / Playwright 13）
□ ruff check . 与 ruff format --check . 干净
□ mypy kb 零错误                               （基线 144 文件）
□ 新增的表过了六问清单（td-01 §10）
□ 改表结构 → 新增 migrations/00NN_*.sql，【不得修改 schema.sql 基线】
□ 碰权限逻辑 → tests/permission 全过，其中 10 条 ★ 必过
□ 碰 ACL 加载/同步 → tests/permission 的 B·5 节（5 条）必过，它守 I-2 的加载接缝
□ 写连接器 → td-02 §7 契约测试通过（不适用的可 skip，但要在能力声明里体现）
□ 新增枚举值 → 用了 text + CHECK 或登记表，没用原生 ENUM
□ 没有引入 is_deleted 之类的软删除列
□ 检索路径的改动 → 确认仍是召回阶段过滤 + 二次校验
```

---

## 六、约定

### 模块按限界上下文切，不按技术层切

```
kb/
  api/            REST 端点、管理后台、渠道出站、前端托管
  ingestion/      连接器与同步            ← TD-02
  parsing/        解析、切分、规范化       ← I-7 / td-01 §2·5
  indexing/       向量化、索引、删除传播
  retrieval/      混合检索、融合、重排     ← TD-04
  generation/     生成与引用绑定
  identity/       身份与授权              ← TD-03
  compliance/     合规、删除、备份、KMS    ← FR-12-04
  governance/     治理与运营
  audit/          审计（只追加）
  <根层>          跨上下文的装配与运维入口：assembly.py / database.py /
                  retention.py / deploy_check.py / backup_drill.py 等
```

❌ 不要建 `parsers/` `retrievers/` `generators/` 这种按技术层切的目录。
新代码先找已有上下文；**确实跨上下文的装配代码才放 `kb/` 根层**，不要往根层堆业务逻辑。

前端在 `web/`（React 19 / TypeScript / Vite / Tailwind v4 / Playwright），
路由：员工门户 `/portal` · 管理控制台 `/console` · Agent 侧边栏 `/embed/sidebar`。

### 数据库

- `schema.sql` 是 **0001 基线，永不修改**；变更一律新增 `migrations/00NN_*.sql`
- 当前 36 张表，迁移到 `0010`
- 开发用 `postgres:17-alpine`，**宿主端口 5433**（5432 常被本地占用）
- 升级既有部署须依次应用 `0004`–`0010`，再跑 `python -m kb.deploy_check`

### 其他

- 档次相关的行为（受众过滤、trust_floor 默认值、留存期、限流阈值、
  内容安全阈值）一律**读配置**，不得硬编码 —— 将来靠部署档案区分产品档次
- 服务保持无状态：会话与任务状态存共享存储，不放进程内，不写本地文件
- 时间戳一律 `timestamptz`；主键一律可读 text ID（`chk_...` / `doc_...`）

### 已知边界 —— 是已知的，不是疏漏，别顺手"优化"

动它们之前先看 `docs/progress.md` 里的说明，确认不是在解决一个已被权衡过的问题：

- 两路召回目前是顺序 `await`；BM25 打分在应用层，候选上限 5000
- 管理端单页 UI 为静态 HTML，身份头手工填入（Phase 1 临时形态）
- 提问原文默认不留存（Q-6 决策，默认从严）
- `PostgresSlotLeaseBackend` 在租约释放前独占一个数据库连接
