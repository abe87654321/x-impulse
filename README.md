<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img alt="x-impulse" src="assets/logo-light.svg" width="320">
  </picture>
</p>

<p align="center">
  <strong>企业知识库 RAG 平台 · 私有化部署</strong><br>
  <sub>Enterprise Knowledge Base RAG Platform — Self-Hosted</sub>
</p>

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-0891B2">
  <img alt="python" src="https://img.shields.io/badge/python-3.12%2B-0891B2">
  <img alt="tests" src="https://img.shields.io/badge/tests-518%20unit%20%2B%2070%20integration-0891B2">
  <img alt="coverage" src="https://img.shields.io/badge/coverage-88%25-0891B2">
  <img alt="typing" src="https://img.shields.io/badge/mypy-0%20errors-0891B2">
</p>

---

把分散在多个源系统中的企业知识，收敛为一组**带权限、带引用、可审计**的检索能力。
对人通过 Web 与 IM，对应用通过 REST。

*Consolidates knowledge scattered across source systems into permission-aware,
citation-bearing, auditable retrieval.*

## 核心能力 / What makes it different

与通用 RAG 方案的差别集中在三处 —— 都是"做对了不显眼、做错了是事故"的地方：

### 权限继承到文档级 / Document-level ACL inheritance

从源系统同步 ACL，**求值时拒绝优先且不比较层级** —— 目录级 `deny` 压过文档级 `allow`，
哪怕用户通过另一个组拿到了那个 allow。这是 NTFS 与 SharePoint 的真实语义。

断开继承（`inheritance_broken`）时，**该节点自身的条目仍适用，只有祖先失效**。
这个标志只在 `ObjectNode` 上表达，由 `build_chain` 从 `acl_entries` 翻译一次 ——
漏了这次翻译就是越权，所以它有专门的回归测试。

过滤发生在**召回阶段**，不是先召回后遮蔽。

### 删除权可举证 / Provable erasure

个人信息在 RAG 架构下散落十处（原文、切块、向量、缓存、日志、备份、精选问答、评测集……）。
贯穿式清除 + 日志与备份用**加密擦除**而非硬删 + 出具删除证明，
区分**逻辑完成**与**物理完成**两个时点。

### 引用可核查 / Verifiable citations

每个事实性句子绑定证据，**无引用不输出**；证据不足时**拒答**而非自由作答。
`Citation` 记录 chunk 的内容哈希与版本号，使历史答案"当时依据了什么"可追溯。

字符偏移量的基准是**规范化正文**，规则集 `norm-v1`：NFC，**禁用 NFKC**
（NFKC 把全角折成半角，中文文档的全部偏移量会变）。

## 当前状态 / Status

> **后端功能基本完整，前端 Phase 1，部分项待客户数据标定。**

| | |
| --- | --- |
| 测试 / Tests | 单元 **518 passed** · 集成 **70 passed** · 前端 Vitest **7** + Playwright E2E **13** |
| 覆盖率 / Coverage | **88%** |
| 类型 / Typing | `mypy kb` 144 文件 **0 errors** · `ruff check .` clean |
| 数据库 / Schema | **36 张表**（`schema.sql` + migrations `0002`–`0010`） |
| 规格 / Specs | PRD v1.8 · TD-01 v1.1 · TD-02 v1.1 · TD-03 v1.2 · TD-04 v1.0 |

**进行中**

- `FR-04-01/02/03` 查询理解 / 改写 / 扩展目前是**规则式**，尚未接 LLM
- `FR-07` 渠道接入工具链就绪，**待客户提供真实凭据后联调**
- 管理端单页 UI 处于 Phase 1，其余页面待 Phase 2
- 浏览器 E2E 仅基础覆盖

**未开始**：`FR-14-10`（未成年人与特殊场景，P2）—— PRD 未给出具体策略，暂缓。

**已知边界**

- 两路召回目前是顺序 `await`；BM25 打分在应用层，候选上限 5000
- 管理端单页 UI 为静态 HTML，身份头手工填入
- 提问原文默认不留存
- `PostgresSlotLeaseBackend` 在租约释放前独占一个数据库连接

## 快速开始 / Quick start

完整步骤见 **[`SETUP.md`](SETUP.md)**。

```bash
python3 -m venv .venv && source .venv/bin/activate
make dev                      # pip install -e ".[dev]"
make up                       # PostgreSQL + Qdrant
make test-unit                # 518 passed, 2 skipped
make test-int                 # 70 passed（需要 make up）
```

环境：Ubuntu · Python **3.12+** · Docker Compose V2 · PostgreSQL 15+ · Qdrant

> 开发用 `postgres:17-alpine`，宿主端口 **5433**（5432 常被本地占用）。
> Python 下限锁 3.12 而非更高：Ubuntu 24.04 自带 3.12、26.04 自带 3.13，客户机器不用装 PPA。

升级既有部署须依次应用 migrations `0004`–`0010`，然后跑 `python -m kb.deploy_check`。

## 架构 / Architecture

```
            Web Portal  ·  Admin Console  ·  Agent Sidebar
                      (React 19 + TS + Vite + Tailwind v4)
                                   │
                              REST / SSE
                                   │
   ┌───────────────────────────────┴────────────────────────────────┐
   │  知识管道 Knowledge pipeline                                     │
   │  ingestion → parsing → indexing → retrieval → generation        │
   ├─────────────────────────────────────────────────────────────────┤
   │  独立上下文 Independent contexts                                  │
   │  identity · compliance · governance · audit                      │
   └───────────────────────────────┬────────────────────────────────┘
                                   │
                 PostgreSQL 15+         Qdrant / Milvus
```

模块按**限界上下文**切，不按技术层切 —— 不会有 `parsers/` `retrievers/` 这种目录。

前端路由：员工门户 `/portal` · 管理控制台 `/console` · Agent 侧边栏 `/embed/sidebar`

## 仓库结构 / Layout

```
AGENTS.md      ★ 编码 agent 常驻指令：硬不变量、文档路由、本期不做
SETUP.md       ★ 启动入口
schema.sql       基线 DDL（迁移编号从 0002 起）
migrations/      增量迁移 0002–0010
docs/            PRD、四份技术设计、各模块 TDD
kb/              后端实现
  api/             REST 端点与管理后台
  ingestion/ parsing/ indexing/ retrieval/ generation/   知识管道
  identity/ compliance/ governance/ audit/               独立上下文
tests/           单元 · 集成 · 契约测试
web/             前端（React 19 / Vite / Tailwind v4 / Playwright）
.kb/             跨会话交接状态
```

## 开发约定 / Conventions

**10 条硬不变量在 [`AGENTS.md`](AGENTS.md) 第一节** —— 本文件不复制它们，
避免产生第二份会漂移的真相。三条最容易写错的：

| | |
| --- | --- |
| **I-1** | 拒绝优先，**不比较层级**。实现成"更具体者优先"会破坏 NTFS 语义并产生越权 |
| **I-2** | 断开继承时该节点自身条目仍适用，只有祖先失效；且只在 `ObjectNode` 上表达 |
| **I-7** | 字符锚点**事后无法补**。规范化规则集 `norm-v1` 见 TD-01 §2·5 |

> **`tests/` 下的文件是规格。** 为了让测试通过去改测试，等于把那些向量白写了。

## 文档 / Documentation

| 做什么 | 读哪份 |
| --- | --- |
| 建表 / 改表结构 / 写迁移 | `docs/td-01-database-schema.md` |
| 写连接器 | `docs/td-02-connector-contract.md` |
| 碰权限、ACL、委派 | `docs/td-03-permission-evaluation.md` |
| 检索链路 | `docs/td-04-retrieval-design.md` |
| 做删除链路 | `docs/fr-12-04-cascading-erasure-design.md` |
| 查某条需求的确切措辞 | `docs/prd.md` |
| 当前进度与已知债务 | `docs/progress.md` |

按任务读，**不要通读** —— PRD 约 1200 行，路由表在 `AGENTS.md` 第二节。

## 许可 / License

本项目采用 **MIT** 或 **Apache License 2.0** 双许可，使用者任选其一。

*Licensed under either of [MIT](LICENSE-MIT) or
[Apache License 2.0](LICENSE-APACHE) at your option.*

除非你明确声明，否则你有意提交给本项目的任何贡献，都将按上述双许可授权，
不附加任何额外条款。

*Unless you explicitly state otherwise, any contribution intentionally submitted
for inclusion in this work by you shall be dual licensed as above, without any
additional terms or conditions.*
