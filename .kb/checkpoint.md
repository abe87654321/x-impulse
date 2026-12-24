# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-24T23:22:43+00:00 |
| HEAD | `42cdb0c932c7` |
| 工作区 | 干净 |
| 单元测试 | 实跑：`518 passed, 2 skipped, 70 deselected`（2.96s，无需数据库） |
| 集成测试 | 实跑：`70 passed, 520 deselected`（94.43s，`make reset` 后空库） |
| 前端 | `npm run lint` / `typecheck` / `test`（7 passed）/ `build` 通过；Playwright E2E 13 passed（本机 Chromium 1248 + `KB_WEB_URL=http://127.0.0.1:18082`） |
| 类型/Lint | `ruff check .` 通过；`mypy kb` 145 文件 0 error |

## 1. 手头这一步

- **目标**：前端重建 Phase 0 + Phase 1（设计文档 `docs/superpowers/specs/2026-12-24-frontend-design.md`，计划 `docs/superpowers/plans/2026-12-24-frontend-phase0-1.md`）。
- **进度**：已完成并提交 `42cdb0c`：
  - `web/` 独立工程（React 19 + TS + Vite + Tailwind v4 + 自建设计系统）；
  - 门户 `/portal`：SSE 流式问答、引用、历史/收藏/反馈、导出、中英切换、响应式；
  - 管理后台 `/console`：概览、知识源 CRUD/下架、文档详情/chunks/重跑/屏蔽、反馈处理、用量分析、系统监控；
  - 坐席侧边栏 `/embed/sidebar`；
  - 后端最小配套：`/v1/me`、`kb/api/frontend.py`（静态托管/SPA 回退/组合层）、`/v1/history` 加 `session_id`、可选 `lang`（拒答本地化 + LLM prompt 语言提示）、`scripts/demo_web_server.py`、`scripts/demo_identity_proxy.py`、`deploy/nginx/demo.conf`；
  - 修复既有流式引用绑定 bug（`[` / `1` / `]` 逐字拆分时误拒答），补回归测试；
  - CI 增加 `web` 与 `web-e2e` job；文档更新 `docs/deployment.md`、`docs/progress.md`。
- **验收**：上述测试/门禁全绿；已用 Playwright 实测门户提问渲染回答+引用、管理后台 6 页、401、移动端溢出、axe 严重违规为零。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 在 Python 字符串里继续扩展现有内嵌 HTML | 用户要求专业前端设计；无组件化/类型/状态管理 |
| 用 Ant Design 默认后台模板 | 模板感强、门户与侧边栏定制弱、包体大；设计文档已选方案 A |
| 管理后台 UI 继续用 `/admin/*` 路由 | 与既有 `/admin/*` API 冲突；已确定 UI 前缀 `/console` |
| 浏览器 E2E 依赖新装 Chromium | 本机已有 `~/.cache/ms-playwright/chromium-1248`，用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指向即可 |
| 直接跑 `pytest -m integration` 前不重置库 | 手工 demo/E2E 写入 default 租户后，审计链全局 `prev_hash` 测试会失败；本地回归前先 `make reset` |

## 3. 卡住的决策

| 编号 | 问题 | 在等谁 |
| --- | --- | --- |
| A-19 | 真实备份系统/桶策略/凭据与非生产验收环境 | 用户/客户基础设施 |
| E-3 | 备份轮转周期具体取值 | 客户基础设施 + 合规 |
| A-15 | 主体级 `raw_object` 按主体重写原文能力 | 产品/合规 |
| Q-16 | 重排模型与 Top-K 默认值，需真实评测基线 | 算法 |

## 4. 下一步

Phase 2：按设计文档 §7.2 清单接入剩余管理页面（检索参数/术语表/灰度、敏感词、精选问答、隐私留存、合规备案、人工干预、线上抽检、评测、知识盲区、冲突检测、查询轨迹、删除可观测、运营看板、SLO、向量库健康、资源隔离、备份设置），复用现有列表/表单/看板模板；旧内嵌页面在对应页面迁移后清理。

```bash
# 后端门禁（本地回归前先 make reset，避免 default 审计链污染）
make reset
.venv/bin/ruff check .
.venv/bin/mypy kb
.venv/bin/pytest -m "not integration" -q
DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest -m integration -q

# 前端门禁
cd web && npm ci && npm run lint && npm run typecheck && npm run test && npm run build

# 人工/E2E 演示（先种子数据再启动后端；结束后如需回归先 make reset）
.venv/bin/python -m kb.demo web/e2e/fixtures/docs "报销时限是多久？"
KB_EMBEDDER=hashing .venv/bin/uvicorn scripts.demo_web_server:app --host 127.0.0.1 --port 18090
cd web && KB_WEB_URL=http://127.0.0.1:18090 PLAYWRIGHT_CHROMIUM_EXECUTABLE=/home/sunzhelin/.cache/ms-playwright/chromium-1248/chrome-linux-arm64/chrome npx playwright test
```

需读：`docs/superpowers/specs/2026-12-24-frontend-design.md` §7.2 / §12；`docs/deployment.md` §4~5。

## 5. 本次会话未解决的疑问

- 新加 CI job（`web`、`web-e2e`）尚未在 GitHub Actions 上实际跑过；`web-e2e` 的 Playwright Chromium 安装与 CI 时长需观察，如超时可降级为 nightly + 发布前门禁（设计文档已记录）。
- 管理后台 UI 的权限感知仅按 reader 角色隐藏导航/写按钮，页面级 403 通过 ErrorState 兜底；尚未逐页覆盖所有角色组合的人工验收。
- 尚未接入真实 Qdrant 向量检索的 UI 演示（本地 `scripts.demo_web_server.py` 默认 `KB_EMBEDDER=hashing` + 内存向量；Postgres lexical 可用）。
