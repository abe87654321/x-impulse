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
.venv/bin/coverage run -m pytest -m "not integration" -q
DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/coverage run -a -m pytest -m integration -q
.venv/bin/coverage report
```
当前基线：mypy 144 文件 0 error；组合覆盖率 88%（单测 511 passed + 集成 68 passed）。
