# 前端重建设计文档（用户门户 / 管理后台 / 坐席侧边栏）

日期：2026-12-24
状态：待评审
采用方案：方案 A（独立 React 前端工程 + 自建设计系统）

---

## 1. 意图与为什么要做

当前企业知识库 RAG 平台的后端 API 已较完整（问答、检索、合规、评测、可观测、管理面等），但前端只是内嵌在 Python 字符串里的 7 个单页 HTML：浏览器默认样式、手填身份请求头、原始 JSON `<pre>` 输出、管理面大量功能只有 API 没有界面。这适合内部联调，不适合向客户演示或作为私有化产品交付。

目标是把现有前端页面升级为可正式交付的前端：

- 用独立前端工程承载用户门户、管理后台、坐席侧边栏；
- 建立统一设计系统与页面模板，所有页面达到可演示/可交付的专业程度；
- 复用现有后端 API，不重写业务逻辑，不改变权限与审计语义；
- 适配私有化离线部署：构建产物随部署包交付，不依赖公网 CDN、字体或遥测。

### 成功标准

1. 客户演示时，管理员与员工看到的界面在视觉、信息架构、状态反馈上像正式企业产品，而不是调试页面。
2. 管理面 P0 功能（FR-08-01/02/03/07/10/11/12 中 Phase 1 范围）全部有可视化界面，不再直接展示 JSON。
3. 用户门户满足 FR-07-01/07/08/09/10：提问、流式回答、引用查看、历史、收藏、导出、中英切换、移动端可用。
4. 前端有类型检查、lint、单元/组件测试与浏览器 E2E；构建产物无外部网络依赖。
5. 私有化部署时无需在生产环境安装 Node，只需后端静态托管或 Nginx 托管已构建的 `dist/`。

---

## 2. 目标 / 非目标 / 反目标

### 目标
- 建立 `web/` 独立前端工程与设计系统。
- 统一用户门户、管理后台、坐席侧边栏的视觉语言与组件。
- 后端只做最小配套：静态资源托管、SPA 路径回退、身份引导接口 `/v1/me`、历史记录补充 `session_id`、可选 `lang` 答案语言支持，以及本地/演示身份代理与网关参考配置。
- 分阶段交付：Phase 1 先完成基础设施 + 核心可演示页面，Phase 2 补全管理面，Phase 3 打磨与嵌入。

### 非目标
- 不重写后端领域模型、权限求值、审计、删除链路或数据库 schema。
- 不实现 Phase 3 的 MCP / Agent 接入界面（AGENTS.md N-1）。
- 不实现任何由 AI 模型驱动的管理动作（A-13，管理面只允许人类显式操作）。
- 不做原生移动 App；FR-07-07 用响应式 Web 满足。
- 不做对客 PF-2 产品档界面。
- 不引入外部 CDN、在线字体、远程分析/遥测脚本。

### 反目标
- 继续在 Python 字符串中拼接 HTML/JS。
- 用 Ant Design 默认模板直接套出一个“千篇一律”的后台而失去产品视觉语言。
- 让前端自行保存/降级身份，或在前端绕过后端权限校验（I-10 仍是服务端责任）。
- 只做页面截图好看，但无 loading/空态/错误态/确认操作/可访问性。
- 为了前端演示修改后端测试期望或绕过审计日志。

---

## 3. 约束

1. **私有化部署**：所有 JS/CSS/字体/图标必须本地打包；禁止运行时请求外网。
2. **后端是纯 ASGI 手写层**：无 FastAPI/Starlette 等框架；当前没有静态文件服务。需要新增一个小型静态托管模块，不引入重型 Python Web 框架。
3. **现有 API 路径不能破坏**：`/v1/*`、`/admin/*`、`/health`、`/metrics`、`/v1/retrieval/diagnostics` 等继续由现有 ASGI app 处理，既有 Python 测试与集成测试保持通过。
4. **身份由网关注入**：现有 API 只接受显式 `x-principal-id`、`x-roles`、`x-tenant-id` 请求头；缺失即 401/400（I-10）。生产环境由网关/IdP 注入，前端不得出现“手填 identity 请求头”的表单。
5. **工具链可用**：开发机已有 Node 24、npm 11、Chromium 缓存；项目当前没有前端依赖。
6. **业务不变量优先**：敏感数据展示（原文、审计、删除证明、合规材料）遵循后端返回与权限，不在前端缓存敏感正文；管理动作保留服务端审计。
7. **技术下限**：后端运行时 Python 3.12；前端构建仅发生在构建机/CI，生产运行不依赖 Node。

---

## 4. 方案对比（已选定）

| 方案 | 内容 | 取舍 |
| --- | --- | --- |
| **A（已选）** | React + TypeScript + Vite + Tailwind CSS + Radix 原语 + 自建设计系统；TanStack Query、React Router、Recharts、i18next | 视觉可控、门户/管理面共用设计语言；需先搭设计系统与基础组件 |
| B | React + Ant Design / Ant Design Pro | CRUD 组件齐全、交付快；但模板感强、门户与侧边栏定制弱、包体大 |
| C | Vue 3 + Vite + Element Plus / Naive UI | 团队熟悉 Vue 时效率高；本仓库无 Vue 既有投入，无额外收益 |
| D（否决） | 继续服务端 HTML + HTMX/Alpine | 轻，但无法达到正式交付的组件化、状态管理与体验一致性要求 |

选择 A 的理由：用户明确要求“专业的前端设计，不要完全不正式的页面”，且产品同时含员工门户、管理后台与嵌入式侧边栏，需要统一设计系统与可定制的品牌视觉。

---

## 5. 总体架构

### 5.1 目录结构

```text
web/
  package.json
  package-lock.json
  vite.config.ts
  tsconfig.json
  eslint.config.js
  index.html              # 门户 + 管理后台 SPA 入口
  sidebar.html            # 坐席侧边栏独立入口（轻量）
  src/
    app/
      portal/             # 门户路由树、Provider、布局
      console/            # 管理后台路由树、布局
      embed/              # 侧边栏入口
      router.tsx
    design-system/
      tokens.css          # 设计 token（CSS 变量）
      primitives/         # Button/Input/Select/Table/Dialog/Drawer/Toast...
      patterns/           # PageHeader/DataTable/FilterBar/FormSection/ChartCard...
    features/
      portal/             # 对话、引用、历史、收藏、反馈、导出
      console/            # sources/documents/feedback/usage/monitor/...
    lib/
      api/                # fetch 封装、按领域拆分的 typed client、错误映射
      auth/               # /v1/me 引导与身份上下文（只读）
      i18n/               # zh-CN / en-US 文案与切换
      format.ts           # 时间、数字、字节、百分比格式化
    styles/
  tests/                  # Vitest + Testing Library + MSW
  e2e/                    # Playwright
kb/api/
  frontend.py             # 静态资源 + SPA 回退 + 身份引导，或由 web 组合层调用
  web.py                  # 用户面 + 管理面 + 前端静态路由的 ASGI 组合（可选）
```

### 5.2 路由划分（避免与现有 API 冲突）

现有管理 API 使用 `/admin/*`，因此管理后台 UI 不能用 `/admin/*` 作为前端路由。确定：

| 入口 | 路线 | 说明 |
| --- | --- | --- |
| 用户门户 SPA | `/`、`/portal`、`/portal/*` | 例如 `/portal/history`、`/portal/answers/:answerId`；`/` 重定向或直接渲染门户 |
| 管理后台 SPA | `/console`、`/console/*` | 例如 `/console/sources`、`/console/documents` |
| 坐席侧边栏 | `/embed/sidebar` | 独立轻量 HTML 入口，可由 iframe 嵌入 |
| 旧 UI 兼容 | `/admin`、`/admin/settings/retrieval/ui`、`/admin/usage/ui`、`/v1/retrieval/diagnostics/ui`、`/sidebar` | Phase 1 可先保留并指向新 SPA 或 301 到 `/console/*`、`/embed/sidebar`；待 E2E 迁移完成后移除内嵌 HTML |
| 现有 API | `/v1/*`、`/admin/*`、`/health`、`/metrics` | 保持不变，后端优先匹配 |

静态资源使用 Vite 默认 `assets/` 带内容哈希；HTML 入口 `Cache-Control: no-cache`，哈希资源 `Cache-Control: public, max-age=31536000, immutable`。构建产物目录默认 `web/dist`，可通过 `KB_WEB_DIST` 覆盖。

### 5.3 后端静态托管与组合

- 新增 `kb/api/frontend.py`：只做 GET/HEAD 静态文件、路径安全校验（禁止 `..` 越界）、SPA fallback。
- 新增组合函数（如 `build_web_app_from_env` 或在 `kb/assembly.py` 增加组合根）：
  - 已知 API 前缀（`/v1/`、`/admin/`、`/health`、`/metrics`）先交给现有 app；
  - 前端路由交给 static app；
  - `/admin` 精确路径重定向到 `/console`。
- 生产可用 Nginx 直接托管 `web/dist` 并反代 API；后端托管是开发与单进程演示的兜底，二者行为一致。
- 既有 `build_app_from_env` / `build_admin_app_from_env` 的返回类型与测试不破坏；新组合函数是增量。

### 5.4 身份与权限

- 新增 `GET /v1/me`：读取网关注入的 `x-principal-id`、`x-roles`、`x-tenant-id`，返回 `{principal_id, tenant_id, roles, channel}`；缺失身份头按现有约定返回 401，不匿名降级。
- 前端启动时调用 `/v1/me` 获取只读身份上下文，用于：
  - 顶栏显示当前用户/租户；
  - 根据 `roles` 控制管理后台导航与操作按钮的可见性（仅体验优化，权限仍由后端判定，403 统一展示无权限页）。
- 生产环境身份由网关/IdP 注入；前端不存储 token，不提供身份头编辑表单。
- **网关契约（Phase 0 交付参考配置）**：仓库新增 `deploy/nginx/demo.conf`（本地/演示用参考配置）与 `docs/deployment.md` 的网关接入说明。规则：
  - 网关必须删除客户端自带的 `x-principal-id`、`x-roles`、`x-tenant-id`、`x-actor-type`，再按 IdP/会话结果注入可信值；
  - 后端服务只监听内网/回环地址，不直接对客户端暴露，防止伪造身份头（I-10）；
  - 参考配置用占位鉴权（如 `auth_request` + 上游身份接口）表达契约，不内置任何账号密码。
- 本地开发：Vite dev server proxy 给 `/v1`、`/admin`、`/metrics` 注入环境变量指定的开发身份（默认 `principal=alice`、`tenant=default`、`roles=system_admin`），可通过 `.env.local` 修改，不写入源码。
- 非 Vite 的本地/演示运行：Phase 0 提供 `scripts/demo_identity_proxy.py`（stdlib HTTP 反向代理，仅绑定 `127.0.0.1`，从环境变量注入固定身份头，启动时打印“仅限本地演示”警告），用于演示后端托管 `dist/` 时的完整浏览器链路；不进生产镜像、不进生产文档的部署步骤。
- E2E：Playwright 通过 `extraHTTPHeaders` 或 demo 代理注入测试身份；保留无身份 401 测试。

---

## 6. 设计系统与视觉方向

### 6.1 设计原则

- **可信、克制、清晰**：企业知识工具，避免花哨渐变与过度动画；以信息层级、留白、排版和状态反馈建立专业感。
- **任务优先**：每个页面先回答“用户要完成什么”，减少噪音；管理面高信息密度但留出呼吸空间。
- **一致的状态语言**：加载（骨架/按钮内 loading）、空态（说明 + 下一步）、错误（原因 + 重试）、成功（Toast/局部反馈）、危险操作（确认弹窗 + 影响说明）。
- **可访问性**：WCAG 2.1 AA；键盘全可达、焦点环清晰、对比度 ≥ 4.5:1、动效尊重 `prefers-reduced-motion`。

### 6.2 设计 Token（初始值，可在实现中微调但需集中管理）

```css
:root {
  --color-bg: #F6F8FB;
  --color-surface: #FFFFFF;
  --color-surface-muted: #F1F5F9;
  --color-border: #E2E8F0;
  --color-border-strong: #CBD5E1;
  --color-text: #0F172A;
  --color-text-muted: #64748B;
  --color-primary: #2457D6;
  --color-primary-hover: #1E4ABD;
  --color-primary-subtle: #EEF3FF;
  --color-success: #15803D;
  --color-warning: #B45309;
  --color-danger: #B91C1C;
  --color-info: #0369A1;

  --radius-sm: 6px;
  --radius-md: 10px;
  --radius-lg: 14px;
  --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.06);
  --shadow-md: 0 8px 24px rgba(15, 23, 42, 0.10);

  --space-1: 4px; --space-2: 8px; --space-3: 12px;
  --space-4: 16px; --space-5: 20px; --space-6: 24px;
  --space-8: 32px; --space-10: 40px;

  --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI",
    "PingFang SC", "Microsoft YaHei", "Noto Sans SC", sans-serif;
  --font-mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
```

- 字体策略：默认系统字体栈（中文优先苹方/微软雅黑/Noto Sans SC），不强制下载远程字体；如产品需要统一品牌字体，可将字体文件随构建产物本地打包。
- 字号层级：12 / 13 / 14 / 16 / 18 / 24 / 30；正文 14–16px，行高 1.5–1.7。
- 布局：管理后台左侧导航 240px（可折叠为 64px 图标栏），顶栏 56px，内容区最大宽度 1440px；门户主阅读列最大宽度 820px，辅助面板 320px，窄屏折叠。
- 表格密度：行高 40–44px，表头固定，支持分页、排序、筛选、列对齐（数字右对齐）。
- 图表：统一分类色板从主色及语义色派生；图表必须带可读标题、单位、图例与空态，并提供表格视图作为无障碍替代。

### 6.3 组件清单（Phase 0 必交付）

- 基础：Button（primary/secondary/ghost/danger）、Input、Textarea、Select、SearchInput、NumberField、Checkbox、Switch、Badge/StatusPill、Tag、Tooltip、Spinner、Skeleton。
- 布局：AppShell（side nav + top bar）、PageHeader（标题/描述/操作）、Breadcrumb、Card、Section、Tabs、SplitPane。
- 数据：DataTable（分页/排序/选择/列配置/空态/骨架）、FilterBar、Pagination、DescriptionList、CodeBlock/JSONViewer。
- 反馈与浮层：Toast、Modal、ConfirmDialog、Drawer、EmptyState、ErrorState、PermissionDenied。
- 业务模式：CitationCard、ChatComposer、MessageThread、KpiCard、ChartCard、FormSection、SaveBar、DateRangePicker。

### 6.4 页面模板

1. **列表页**：PageHeader + 主操作 + FilterBar + DataTable + 分页 + 行内/批量操作 + 空/错/载态。
2. **详情抽屉**：从列表打开，展示元数据、关联对象、历史/审计入口；关闭后保留列表筛选状态。
3. **表单页/设置页**：分区表单 + 字段说明 + 校验 + 未保存提示 + 保存/重置；高级/灰度设置显示影响范围说明。
4. **看板页**：时间范围/分组筛选 + KPI 卡 + 趋势/分布图表 + 可下钻或对应明细表；无数据时给明确空态。
5. **对话页**：会话流 + 引用卡片 + 输入框（多行、发送快捷键、禁用/重试）+ 流式输出 + 反馈按钮 + 历史/收藏侧栏。

---

## 7. 信息架构与页面规划

### 7.1 用户门户（`/portal`）

- 对话主页：新会话、流式回答、逐句引用展示（文档标题/章节/页码/定位信息）、拒答状态说明。
- 会话上下文：前端保存当前会话的 `session_id`（由 `/v1/ask` / `/v1/ask/stream` `done` 返回），同一页面内可继续追问；刷新后不恢复历史对话流（Phase 1 范围）。
- 历史记录：使用现有 `GET /v1/history`（query 级列表）。Phase 1 做一处**向后兼容的增量字段**：在历史的每条记录中补充 `session_id`（`queries` 表已有该列），前端据此提供“导出该会话”（`/v1/sessions/{session_id}/export`）和查看答案详情（`/v1/answers/{answer_id}`）。`raw_text` 默认 `NULL`（FR-12-16），界面显示“提问原文未留存”，不把该状态当错误。**不承诺跨会话列表/恢复/继续会话**——那需要新的会话聚合端点，列入 Phase 2 候选并按需立项。
- 收藏：收藏/取消收藏、列表查看、分享链接（走 `/v1/answers/{id}` 权限校验）。
- 反馈：点赞/点踩与反馈提交（`/v1/feedback`）。
- 界面：中英文切换、响应式（375 / 768 / 1440）、键盘可用、移动端单列底部输入。
- 错误态：401 未登录提示、429 展示重试时间、无答案/拒答区分展示、网络错误可重试。

### 7.2 管理后台（`/console`）

导航分组建议（Phase 2 全部落地）：

```text
概览
知识：知识源、文档、术语表
质量：反馈处理、精选问答、知识盲区、冲突检测、评测与抽检
合规与安全：敏感词策略、隐私与留存、生成式 AI 合规、备案材料、人工干预
运行与观测：用量分析、系统监控、检索参数与灰度、查询轨迹、运营看板、SLO、向量库健康、资源隔离、删除可观测
设置：备份设置、资源隔离策略
```

**Phase 1（核心可演示）页面与现有 API：**

| 页面 | 路由 | 对接 API |
| --- | --- | --- |
| 概览 | `/console` | `/admin/monitor`、`/admin/usage`（摘要）或现有健康接口 |
| 知识源管理 | `/console/sources` | `GET/POST /admin/sources`、`GET/PUT/DELETE /admin/sources/{id}`、`POST /admin/sources/{id}/takedown` |
| 文档管理 | `/console/documents` | `GET /admin/documents`、`GET /admin/documents/{id}`、屏蔽/重跑接口 |
| 反馈处理 | `/console/feedback` | `GET /admin/feedback`、`GET/POST /admin/feedback/{id}` |
| 用量分析 | `/console/usage` | `GET /admin/usage` |
| 系统监控 | `/console/monitor` | `GET /admin/monitor`（以实际模块路由为准） |

**Phase 2 页面（复用同一模板逐项接入）：**
检索参数/术语表/灰度、敏感词与内容安全、精选问答、隐私与留存、合规与备案、人工干预、线上抽检、评测集/自动评测/回归对比、知识盲区、冲突检测、查询轨迹、删除可观测、运营看板、SLO、向量库健康、资源隔离、备份设置。

> 具体请求/响应字段以各 `kb/api/admin_*.py` 实现为准，前端 API client 按领域建模块并保持类型与后端字段对齐。后端改动保持最小且向后兼容：`/v1/me`、静态托管、`/v1/history` 增加 `session_id`、可选 `lang` 本地化参数（见 §9）；不改变既有 API 语义，不新增其他业务端点。

### 7.3 坐席侧边栏（`/embed/sidebar`）

- 轻量独立入口，320px 宽宿主适配；可指定 `principal`/`tenant` 仅用于开发兼容，生产由网关注入身份。
- 提问、流式或一次性回答、引用展开、错误态、加载态；不加载管理后台 bundle。
- 支持 iframe 嵌入的 `postMessage` 预留接口（Phase 3），Phase 1 先保证独立可用。

---

## 8. 数据层与状态管理

- **API client**：基于 `fetch` 的统一封装（`web/src/lib/api/client.ts`），集中处理 JSON 编解码、错误码映射、超时/取消、`credentials: "same-origin"`。
- **服务端状态**：TanStack Query 管理缓存、失效与重试；查询键按 `[domain, resource, params]` 组织；写操作成功后精准失效对应 query。默认不缓存含原文/敏感数据的响应到持久化存储。
- **本地 UI 状态**：React 组件状态 + 轻量 context（主题/语言/身份）；不引入 Redux 等重型全局状态。
- **流式回答**：`/v1/ask/stream` 使用 `fetch` 流式读取（SSE/NDJSON 按现有后端格式解析），支持中止、逐句渲染、错误保留已输出内容并提示重试。
- **错误映射**：
  - 401 → 跳转/展示未登录状态（不匿名降级）；
  - 403 → 内联 PermissionDenied，不隐藏原因；
  - 400 → 表单字段错误或通用提示；
  - 429 → 展示 `Retry-After` 倒计时/禁用提交；
  - 5xx/网络错误 → ErrorState + 重试按钮，不吞错。
- **表单**：使用 Zod 做前端校验与类型推导；复杂配置（如检索参数）显示当前值/暂存值/灰度比例与影响说明；提交前确认。

---

## 9. 国际化与可访问性

- `i18next` + `react-i18next`，默认 `zh-CN`，支持 `en-US`；语言持久化在 `localStorage`，同步 `<html lang>`；门户与管理后台共用语言切换（管理后台优先中文文案，Phase 2 补齐英文）。
- 所有用户可见文案走翻译键，避免散落硬编码；日期/数字使用 `Intl.*`。
- **FR-07-10「答案支持中英切换」的最小后端配套（Phase 1）**：
  - `/v1/ask` 与 `/v1/ask/stream` 请求体接受可选 `lang: "zh" | "en"`（缺省按问题语言推断，保持现有调用兼容）；
  - 拒答文案按语言返回（新增英文拒答文案，`DEFAULT_REFUSAL` 保持不变以兼容现有测试）；
  - OpenAI 兼容生成器在 prompt 中注入目标语言指令（如“请用英文回答”）；抽取式生成器直接返回知识库原文，不翻译（页面标注来源语言/原文）；
  - `queries.lang` 仍按现有逻辑记录问题语言；生成本地化不改变引用绑定校验。
- 可访问性落地检查：语义化 HTML、可见 focus、模态焦点陷阱与 Esc 关闭、表格 caption/scope、图表表格替代、错误 `aria-live`、图标按钮 `aria-label`、移动端触控目标 ≥ 44px。

---

## 10. 测试与验收

### 10.1 前端质量门禁

```bash
cd web
npm ci
npm run lint        # ESLint
npm run typecheck   # tsc --noEmit
npm run test        # Vitest + Testing Library + MSW
npm run build       # Vite 生产构建
npm run e2e         # Playwright（需后端、数据库与 Chromium）
```

**CI 策略（明确决定）**：
- 现有 Python CI 增加一个 `web` job：Node 24，执行 `npm ci`、`lint`、`typecheck`、`test`、`build`，每次 push/PR 必跑。
- 增加一个 `web-e2e` job：Node 24 + PostgreSQL service + Chromium（`npx playwright install --with-deps chromium` 或缓存）+ 以 `scripts/demo_identity_proxy.py` 启动的后端，执行核心 E2E/axe 用例；PR 必跑。若 CI 时长成为阻塞，可将其改为 nightly + 发布前手动门禁，但 Phase 1 验收必须至少跑通一次完整 E2E。
- 前端构建所需依赖仅在 CI/构建机；生产镜像不安装 Node。
- Python dev 依赖补充 `uvicorn`（本地服务与 E2E 启动用）；`web/` devDependencies 含 `playwright`、`@axe-core/playwright`。

### 10.2 测试层次

- 单元/组件：设计系统组件、API client 错误映射、表单校验、i18n 切换、状态组件（loading/empty/error）。
- 集成：MSW 模拟 `/v1/*`、`/admin/*` 响应，覆盖关键页面流程与 401/403/429/5xx。
- E2E（Playwright，Chromium）：门户提问/引用/历史/收藏/导出、移动端视口、管理后台关键页面只读与典型 CRUD、无身份 401、无 console error。
- 可访问性：主流程页面跑 axe（或 `@axe-core/playwright`）零严重违规作为 Phase 1 验收。
- 后端：现有 pytest 单元 511 + 集成 70 保持全绿；新增 `/v1/me` 与静态托管单测/集成测试。

### 10.3 验收标准（Phase 1 退出条件）

- `npm run lint / typecheck / test / build` 全部通过；Playwright E2E 通过。
- 门户与管理后台在 375px / 768px / 1440px 无横向溢出，核心流程键盘可用。
- 所有列表/表单具备 loading、空态、错误态；危险操作均有确认；无页面直接输出原始 JSON `<pre>`。
- 构建产物无外网请求（无 CDN/远程字体/分析脚本）；生产可仅由 Python 静态托管或 Nginx 托管运行。
- 现有后端测试不回归；旧内嵌页面要么保留兼容，要么已迁移并更新对应 E2E。

---

## 11. 部署与交付

- 构建阶段：`npm ci && npm run build` 产出 `web/dist/`。
- 运行阶段：
  - 方案 1（推荐）：Nginx 托管 `web/dist`，`/v1`、`/admin`、`/health`、`/metrics` 反代到后端，并按 §5.4 网关契约注入身份头；仓库提供 `deploy/nginx/demo.conf` 作为参考模板（生产由客户或交付团队按实际 IdP 替换鉴权段）；
  - 方案 2（单进程/本地演示）：后端 `kb/api/frontend.py` 从 `KB_WEB_DIST`（默认 `web/dist`）托管并提供 SPA 回退；非 Vite 本地演示通过 `scripts/demo_identity_proxy.py`（仅 `127.0.0.1`）注入演示身份，或在已配置网关的环境由网关注入。
- 生产镜像不需要 Node；`node_modules` 不进入运行镜像。
- 前端构建产物纳入发布检查（存在 `index.html`、`assets/` 完整、无外链）。
- 文档更新：`docs/deployment.md` 增加前端构建与托管说明；`docs/progress.md` 记录前端阶段进展。

---

## 12. 分阶段交付计划

### Phase 0 · 基础设施与设计系统（前置）
1. 初始化 `web/`（Vite + React + TS + Tailwind + ESLint + Prettier + Vitest + Playwright）。
2. 落地设计 token、基础组件、AppShell、PageHeader、DataTable、Dialog/Drawer/Toast、空/错/载态。
3. 新增 `GET /v1/me`、`/v1/history` 的 `session_id` 增量字段、静态托管/组合层；Vite dev proxy 注入开发身份；新增 `deploy/nginx/demo.conf` 与 `scripts/demo_identity_proxy.py`；Python dev 依赖加 `uvicorn`。
4. 建立前端质量门禁脚本与 CI 入口（新增 `web` 与 `web-e2e` job）；更新 `Makefile`（如 `make web-build`、`make web-test`）。
5. 输出可点击的样式导轨（Storybook 或内部 `/console/_design` 路由，二选一）供验收视觉基线。

**退出条件**：`npm run build` 可通过后端托管访问；设计系统页面可评审；无身份请求 `/v1/me` 返回 401。

### Phase 1 · 用户门户 + 管理后台 P0
1. 用户门户完整流程（流式提问、引用、历史、收藏、反馈、导出、中英切换含答案语言配套、响应式）。
2. 管理后台统一布局 + 概览、知识源、文档、反馈、用量、系统监控。
3. Playwright E2E 与 axe 检查接入；迁移/下线对应旧内嵌页面。
4. 更新部署文档、网关接入说明与人工验收步骤。

**退出条件**：10.3 全部满足；可由客户视角完整演示。

### Phase 2 · 管理面补全
- 按 7.2 清单逐项接入剩余管理页面，统一使用列表/表单/看板模板。
- 权限感知导航与 403 体验、审计详情展示、灰度/参数配置的草稿与发布预览。
- 补充各页面组件测试与 E2E 关键路径。

### Phase 3 · 打磨与嵌入
- 坐席侧边栏 iframe/`postMessage` 集成规范与轻量包体优化。
- 暗色主题 token（如客户需要）、性能优化（路由拆包、首屏预算）、视觉回归测试。
- 可访问性与多语言全面复查。

---

## 13. 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 新增构建链影响私有化交付 | 生产不依赖 Node；构建产物落盘；CI 校验静态产物；保留后端单进程托管方案 |
| `/admin` API 与 UI 路由冲突 | 管理后台采用 `/console/*`，API 路径保持 `/admin/*` 不变 |
| 网关身份方案在本地不可用 | Vite dev proxy / Playwright headers 注入开发身份；页面不出现身份表单 |
| 大量管理 API 字段不一致/无 OpenAPI | 按模块建立 typed client 与后端字段对照；Phase 1 只接 P0，逐页验收；必要时补充接口契约测试 |
| 前端范围膨胀 | 严格按 Phase 1 退出条件交付；Phase 2 逐页排队，不先做非 P0 页面 |
| 旧页面/E2E 回归 | 旧内嵌 HTML 在迁移完成前保留；迁移时同步更新 `tests/api/test_channel_smoke_and_browser.py` 与文档 |

---

## 14. 留给实现阶段的明确决定（我的默认选择）

- 使用 npm 与 `package-lock.json`；不引入 pnpm/yarn。
- 单页 SPA 入口 `web/index.html` 承载门户与管理后台（按路由懒加载拆包）；`web/sidebar.html` 为侧边栏独立入口。
- 管理后台 UI 路由前缀为 `/console`；用户门户为 `/portal`；侧边栏为 `/embed/sidebar`。
- 图标使用本地打包的 `lucide-react`（不引远程图标字体）。
- 组件原语用 Radix UI，样式用 Tailwind + CSS 变量 token；不引入 Ant Design。
- 后端新增 `/v1/me` 与 `kb/api/frontend.py`，不改既有 API 语义。
- Phase 1 不启用暗色主题；token 预留扩展能力。
- 历史记录按现有 `/v1/history` 的 query 级语义实现；Phase 1 仅补充 `session_id` 字段用于导出与答案详情，跨会话聚合/恢复放到 Phase 2 再评估。
- 身份演示链路：生产由网关按 §5.4 契约注入可信头；本地/演示用 `scripts/demo_identity_proxy.py`（仅回环地址）或 Vite proxy，不把身份输入框做进页面。
- FR-07-10 的答案语言：Phase 1 增加可选 `lang` 参数与拒答本地化、生成 prompt 语言指令；抽取式生成器不翻译知识库原文。
- Playwright E2E 进 CI（独立 `web-e2e` job）；如果运行时长成为问题，可降级为 nightly + 发布前门禁，但不能取消 Phase 1 验收要求。
