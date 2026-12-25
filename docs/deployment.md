# 部署与联调清点 / Deployment Checklist

## 1. 数据库迁移
按文件名顺序应用 `schema.sql` 与 `migrations/*.sql`（当前 `0002` ~ `0010`，共 36 张表）。
生产升级至少需要本次新增迁移：
- `0004_feedback_workflow.sql`
- `0005_eval_runs.sql`
- `0006_source_authorization.sql`
- `0007_human_intervention.sql`
- `0008_query_traces.sql`
- `0009_online_review.sql`
- `0010_user_favorites.sql`

部署前运行自检（退出码 0 表示通过）：

```bash
DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/python -m kb.deploy_check
```

自检内容：表数量/关键表完整性；审计加密成对配置（`KB_KEK_BASE64` + `KB_AUDIT_PII_PEPPER`）；
`KB_RETAIN_RAW_QUESTIONS` 取值；KMS Vault、S3、Qdrant、渠道凭据不完整告警/阻断。

## 2. 组合根装配要点
- `build_app_from_env(answers, ...)` 已装配：ChatService（含内容安全/合规/精选问答/干预/在线抽检/追踪）、
  Feedback、Observability、AnswerAccess、UserLibrary、SessionExport、渠道签名环境、渠道发送器。
- 管理面：`build_admin_app_from_env(dsn, environ, document_rerunner=..., eval_runner=...)`
  - `eval_runner` 必须由部署方注入（评测集跑批真实执行器）
  - 所有管理面单页与 API 通过 `/admin`、`/admin/ui` 导航；`/metrics` 暴露 Prometheus
- 索引流水线（自行装配时）必须注入：
  - `authorization=PostgresSourceAuthorizationChecker(...)`（FR-14-05 未授权阻断）
  - `index_gate=RuntimeIndexingGate(ResourceIsolationService(PostgresSettingsStore(...)), query_probe=SystemLoadQueryCapacityProbe(), slot_backend=PostgresSlotLeaseBackend())`（多副本共享并发租约用 advisory lock；单副本可省略 slot_backend）
  - `audit=...`（抑制命中写 security 审计）
- 渠道：`KB_WECOM_WEBHOOK_URL` / `KB_WECOM_TOKEN`、`KB_DINGTALK_WEBHOOK_URL` /
  `KB_DINGTALK_SECRET`、`KB_SLACK_BOT_TOKEN` / `KB_SLACK_SIGNING_SECRET` / `KB_SLACK_API_BASE`。
  可用 `python -m kb.channel_smoke --channel wecom` 检查凭据就绪，`--send` 才实际回推。

## 3. 质量门禁
```bash
.venv/bin/ruff check .
.venv/bin/mypy kb
.venv/bin/pytest -m "not integration" -q
DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest -m integration -q

# 前端门禁
cd web
npm ci
npm run lint
npm run typecheck
npm run test
npm run build
```
当前基线：mypy 145 文件 0 error；单元 519 passed + 集成 70 passed；前端 Vitest 与 Playwright E2E 通过。

## 4. 前端构建与托管（Phase 0/1）

前端位于 `web/`（React + TypeScript + Vite + Tailwind v4 + 自建设计系统）。

### 构建
```bash
cd web
npm ci
npm run build      # 产出 web/dist（index.html、sidebar.html、assets/）
```
生产镜像不需要 Node；只在构建阶段安装前端依赖。发布产物请带上完整 `web/dist`，不要引入任何外部 CDN/远程字体。

### 托管方式
1. **推荐：Nginx** 托管 `web/dist` 并反代 `/v1`、`/admin`、`/health`、`/metrics` 到后端；参考配置见 `deploy/nginx/demo.conf`（使用前必须按实际 IdP 替换身份注入段）。
2. **单进程/演示**：后端直接托管 `web/dist`：
   - 前端 UI 路由：`/portal`（员工门户）、`/console`（管理后台）、`/embed/sidebar`（坐席侧边栏）；
   - 旧路径 `/admin`、`/admin/ui` 重定向到 `/console`；`/sidebar` 重定向到 `/embed/sidebar`；
   - 静态目录可通过 `KB_WEB_DIST` 覆盖（默认 `web/dist`）；
   - 本地演示服务入口：`KB_EMBEDDER=hashing .venv/bin/uvicorn scripts.demo_web_server:app --host 127.0.0.1 --port 18090`。
3. **本地 Vite 开发**：`cd web && npm run dev`；Vite proxy 会把 `/v1`、`/admin`、`/metrics` 转发到 `KB_API_URL`（默认 `http://127.0.0.1:18090`）并注入开发身份头（`KB_DEV_PRINCIPAL` / `KB_DEV_ROLES` / `KB_DEV_TENANT`，默认 `alice` / `system_admin` / `default`）。

### 身份网关契约（必读）
- 生产环境必须由网关/IdP 校验身份，并**先剥离客户端自带的** `x-principal-id`、`x-roles`、`x-tenant-id`、`x-actor-type`，再注入可信值；
- 后端服务只监听内网/回环地址，不直接暴露给客户端，否则客户端可伪造身份头（I-10）；
- 前端启动时调用 `GET /v1/me` 读取身份并据此展示用户/角色；缺失身份头返回 401；
- 本地/非生产演示必须通过演示代理访问（直接访问后端 18090 没有身份头会得到 401）：
  ```bash
  # 终端 1：后端只监听回环
  KB_EMBEDDER=hashing .venv/bin/uvicorn scripts.demo_web_server:app --host 127.0.0.1 --port 18090

  # 终端 2：演示身份代理（浏览器打开 http://127.0.0.1:18091/portal 或 /console）
  KB_DEMO_PRINCIPAL=alice KB_DEMO_ROLES=system_admin KB_DEMO_TENANT=default \
    .venv/bin/python scripts/demo_identity_proxy.py --backend http://127.0.0.1:18090 --port 18091
  ```
  局域网演示（手机/其他电脑访问）可在代理上加 `--allow-lan` 显式暴露到 0.0.0.0，并放行防火墙端口；此时局域网内任何人都共享固定演示身份，**禁止用于生产或不可信网络**。后端仍只监听 127.0.0.1，不直接暴露。

### 前端相关 API 增量（向后兼容）
- `GET /v1/me`：返回 `{principal_id, tenant_id, roles, channel}`；缺身份 401、缺租户 400。
- `GET /v1/history` 返回项新增 `session_id`（用于会话导出链接）。
- `/v1/ask` 与 `/v1/ask/stream` 支持可选 `lang: "zh" | "en"`：拒答文案与 OpenAI 兼容生成 prompt 语言提示随语言切换；抽取式生成器不翻译知识库原文。
- `POST /admin/documents/upload`（管理面，写角色）：JSON `{source_id, filename, content, mime_type?}`；当前支持 `.txt/.md/.markdown` UTF-8 文本，单文件 ≤ 2 MB；知识源必须已登记 `authorization_basis`（FR-14-05），文档受众固定 `internal_only`（I-8）。

## 5. 浏览器 E2E

需要 PostgreSQL、构建后的 `web/dist` 与演示数据：

```bash
# 1) 应用 schema + migrations 并准备演示数据
python -m kb.demo web/e2e/fixtures/docs "报销时限是多久？"

# 2) 启动后端
KB_EMBEDDER=hashing .venv/bin/uvicorn scripts.demo_web_server:app --host 127.0.0.1 --port 18090

# 3) 运行 Playwright（本机已有 Chromium 时可指定路径）
cd web
KB_WEB_URL=http://127.0.0.1:18090 npx playwright test
```

CI 中 `web` job 运行 lint/typecheck/unit/build，`web-e2e` job 运行浏览器 E2E（Chromium + PostgreSQL + 演示数据）。

> 注意：演示/E2E 数据会写入 `default` 租户的审计链；本地跑完 `kb.demo` 或 E2E 后若要跑 `pytest -m integration`，先 `make reset` 恢复空库（审计链测试假设 `audit_log` 为空）。
