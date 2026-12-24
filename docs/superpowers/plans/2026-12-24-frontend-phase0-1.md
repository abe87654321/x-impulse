# 前端重建 Phase 0 + Phase 1 实施计划

> **For agentic workers:** 按任务顺序执行，每个任务有独立可验证交付物；使用 ECC 技能：`intent-driven-development`（验收口径）、`e2e-testing` / `browser-qa`（浏览器验证）、`verification-loop`（收尾验证）。

**Goal:** 落地独立前端工程 `web/` 与设计系统，完成用户门户、管理后台 P0 页面与坐席侧边栏，并补齐后端最小配套（身份引导、静态托管、历史 `session_id`、演示网关）。

**Architecture:** React + TypeScript + Vite + Tailwind v4 + Radix 原语风格自建设计系统；门户与后台同一 SPA（`/portal`、`/console`），侧边栏独立入口 `/embed/sidebar`；后端新增 `kb/api/frontend.py` 静态托管与组合层，既有 `/v1/*`、`/admin/*` API 不变。

**Tech Stack:** React 19, TypeScript, Vite, Tailwind CSS v4, TanStack Query, React Router, i18next, Recharts, lucide-react, Vitest, Playwright；后端 Python 3.12 ASGI（stdlib）。

**Spec:** `docs/superpowers/specs/2026-12-24-frontend-design.md`

## 验收口径（ECC intent-driven Quick Capture）

- Goal：客户演示时，管理员与员工使用专业、统一的 Web 界面完成门户问答与管理后台 P0 操作。
- In scope：门户（流式提问/引用/历史/收藏/反馈/导出/中英/响应式）、管理后台（概览/知识源/文档/反馈/用量/系统监控）、侧边栏、静态托管与演示身份链路。
- Out of scope：跨会话历史恢复、Phase 2 其余管理页面、暗色主题、MCP/Agent 界面。
- AC-001：`npm run build` 产出 `web/dist`，后端 `build_web_app_from_env` 可访问 `/portal`、`/console`、`/embed/sidebar`；未知 API 仍走原 app。
- AC-002：`GET /v1/me` 有身份头返回 200 + 身份字段，缺 `x-principal-id` 返回 401；无身份时的管理 API 仍 401。
- AC-003：`GET /v1/history` 返回项包含 `session_id`（Postgres 路径），既有字段与测试兼容。
- AC-004：门户页面可用 `x-principal-id`（Vite proxy 或演示代理注入）调用 `/v1/ask/stream` 流式展示回答与引用，并展示历史/收藏/导出/反馈。
- AC-005：管理后台 6 个 P0 页面均从真实 API 取数，具备 loading/empty/error 状态，无原始 JSON `<pre>` 展示；破坏性操作有确认弹窗。
- AC-006：`npm run lint`、`npm run typecheck`、`npm run test`、`npm run build` 通过；`pytest -m "not integration"` 与新增后端测试通过；`ruff check .`、`mypy kb` 通过。
- AC-007：375px/768px/1440px 无横向溢出；主流程无 console error。
- 验证：单元/组件测试 + 后端 pytest + 浏览器 E2E（Playwright，需后端与 DB）+ 手动验收步骤。
- Blocking questions：无（按设计文档 §14 默认决定执行）。

## 任务

### Task 1: 后端最小配套（身份 / 静态托管 / history session_id / 演示代理）
**Files:** `kb/api/app.py`, `kb/api/frontend.py`(new), `kb/assembly.py`, `kb/api/user_library.py`, `scripts/demo_identity_proxy.py`(new), `deploy/nginx/demo.conf`(new), `pyproject.toml`, `tests/api/test_frontend.py`(new), `tests/api/test_app.py`(modify)
- [ ] 新增 `/v1/me` 路由：解析 `x-principal-id/x-tenant-id/x-roles/x-channel`，缺 principal 401、缺 tenant 400，返回身份 JSON。
- [ ] 新增 `kb/api/frontend.py`：安全静态文件服务、SPA fallback（`index.html` / `sidebar.html`）、`compose_web_app` 路由分发（`/admin`→`/console`、`/admin/ui`→`/console`、`/sidebar`→`/embed/sidebar`，`/console*`、`/portal*`、`/embed*`、`/assets*`、`/`→前端）。
- [ ] `kb/assembly.py` 新增 `build_web_app_from_env(answers, *, dsn=None, retrieval=None, environ=None)`。
- [ ] `_HISTORY_SQL` 与 history 返回补 `session_id`（`queries.session_id`，无则 None）。
- [ ] `scripts/demo_identity_proxy.py`：stdlib 反向代理，仅绑定 127.0.0.1，注入 env 身份头；`deploy/nginx/demo.conf` 参考配置；`pyproject.toml` dev 依赖加 `uvicorn`。
- [ ] 测试：`/v1/me` 200/401/400；静态路由/SPA fallback/路径穿越拒绝/admin 跳转；history `session_id` 单测；运行 `pytest -m "not integration" -q`、`ruff check .`。

### Task 2: 前端工程骨架与设计系统
**Files:** `web/package.json`, `web/vite.config.ts`, `web/tsconfig.json`, `web/index.html`, `web/sidebar.html`, `web/eslint.config.js`, `web/src/**`, `Makefile`
- [ ] 初始化 Vite + React + TS + Tailwind v4 + Vitest + ESLint；安装依赖并生成 `package-lock.json`。
- [ ] 设计 token（`tokens.css`/`app.css`）、`cn()`、基础组件：`Button`、`Input`、`Select`、`Textarea`、`StatusPill`、`Card`、`Spinner`、`EmptyState`、`ErrorState`、`PageHeader`、`ConfirmDialog`、`Drawer`、`Toast`（provider）、`DataTable` 模式。
- [ ] `api/client.ts`：fetch 封装、ApiError（status/error/message/retryAfter）、统一错误文案；`api/types.ts` 类型。
- [ ] `i18n`（zh-CN/en-US）与 `useLocale`；`Intl` 日期/数字格式化。
- [ ] Makefile `web-build` / `web-test` / `web-lint` target；应用可被后端静态托管。
- [ ] 验证：`npm run build`、`npm run lint`、`npm run typecheck`。

### Task 3: 用户门户（`/portal`）
**Files:** `web/src/app/portal/**`, `web/src/features/portal/**`
- [ ] 门户外壳：顶栏（品牌/新会话/历史/收藏/语言/用户）、响应式布局、移动端侧栏抽屉。
- [ ] 对话：`/v1/ask/stream` SSE 解析（sentence/refusal/done/error），流式逐句渲染、引用卡片、拒答态、429/401/5xx 错误态、停止/重试、反馈（👍/👎 调 `/v1/feedback`）、收藏按钮。
- [ ] 历史/收藏面板：`/v1/history`（展示 `raw_text ?? 未留存`、答案、时间、导出链接 `/v1/sessions/{session_id}/export?format=markdown|html`、打开答案详情 `/v1/answers/{id}`）、`/v1/favorites`（列表/收藏/删除）。
- [ ] 当前会话导出按钮（有 `session_id` 时）。
- [ ] 验证：构建 + 组件测试 + 浏览器检查。

### Task 4: 管理后台 P0（`/console`）
**Files:** `web/src/app/console/**`, `web/src/features/console/**`
- [ ] `ConsoleLayout`：分组侧边导航、顶栏（租户/用户/角色、语言、退出无）、移动端折叠、根据角色隐藏无权限项（后端 403 仍兜底）。
- [ ] 概览 `/console`：调 `/admin/monitor`、`/admin/usage` 展示健康、队列、延迟、提问趋势摘要卡。
- [ ] 知识源 `/console/sources`：列表、筛选、创建/编辑弹窗（字段校验）、删除确认、源级 takedown；源受众默认 internal_only 且放宽需显式选择。
- [ ] 文档 `/console/documents`：来源/状态筛选、分页、详情抽屉（元数据 + chunks）、单篇重跑、屏蔽确认。
- [ ] 反馈 `/console/feedback`：状态/评分筛选、详情抽屉、分配专家/解决/wontfix 操作与确认。
- [ ] 用量 `/console/usage`：时间范围/分组筛选、KPI 卡、分组图表（Recharts）+ 明细表。
- [ ] 系统监控 `/console/monitor`：健康、队列指标、延迟、CPU/GPU 卡；30s 自动刷新。
- [ ] 验证：构建 + 类型/lint + 组件测试；无原始 JSON 展示。

### Task 5: 坐席侧边栏与导航兼容
**Files:** `web/src/sidebar.tsx`, `web/src/app/embed/**`
- [ ] 独立 `sidebar.html` 入口；紧凑提问、流式回答、引用卡、错误/加载态；从 `/v1/me` 取身份（开发环境由代理注入）。
- [ ] 旧路径 `/sidebar` 重定向到 `/embed/sidebar`；旧内嵌 UI 保留兼容（Phase 2 清理）。
- [ ] 验证：构建产物包含 `sidebar.html` 与 assets；后端可访问 `/embed/sidebar`。

### Task 6: 测试、浏览器验收与文档
**Files:** `web/src/**/*.test.tsx`, `web/e2e/**`, `tests/api/test_channel_smoke_and_browser.py`(modify/new), `docs/deployment.md`, `docs/progress.md`, `README`/`SETUP.md`(if needed), `.github/workflows/ci.yml`
- [ ] Vitest：api client 错误映射、i18n、关键组件/页面（MSW 或 mock fetch）。
- [ ] Playwright：门户提问/流式/引用/历史/收藏渲染；管理后台 sources/documents/feedback/usage/monitor 烟雾 + 401；移动端视口；axe 检查主流程。
- [ ] 更新 CI：`web` job（lint/typecheck/test/build）与 `web-e2e` job（Postgres + 后端 + Chromium），或记录降级门禁说明。
- [ ] 更新 `docs/deployment.md`（前端构建/静态托管/网关契约/演示代理）、`docs/progress.md`；验收步骤。
- [ ] 最终验证：`npm run lint && npm run typecheck && npm run test && npm run build`；`pytest -m "not integration" -q`；`DATABASE_URL=... pytest -m integration -q`（相关新增/回归）；`ruff check .`；`mypy kb`；`git status` 干净后提交。
