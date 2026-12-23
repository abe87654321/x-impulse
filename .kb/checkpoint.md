# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T11:56:00+00:00 |
| HEAD | `5c3dfe00a705`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`445 passed, 2 skipped, 50 deselected`（0.90s，无需数据库） |
| 集成测试 | 实跑：`50 passed, 447 deselected`（32.49s，`make up` 后；已应用迁移 0004） |

## 1. 手头这一步

- **本轮新增完成**：
  - **统一管理面 ASGI 入口**（`d2de743`）：`kb/api/admin_app.py` 新增
    `compose_admin_apps` / `create_admin_app` / `ROUTE_MATCHERS`，把 sources/documents/
    backup/retrieval/content_safety/privacy/feedback/curated_qa/usage/monitor/gaps/conflicts
    组合到同一路由；`/admin/sources/{id}/takedown` 归 documents 优先；
    未配置或未知路径返回 404。`kb/assembly.py::build_admin_app_from_env` 可装配全部服务。
  - **FR-08-09 冲突检测报告**（`a809f77`）：`kb/governance/conflict_detection.py`
    规则检测（极性冲突：允许/应当 vs 禁止/不得；数值冲突：去掉数字后表述近似但数字不同；
    跳过同一文档内配对；仅读取 `status='indexed'` 文档 chunk）；`GET /admin/conflicts`
    （`min_similarity` 默认 0.6，`limit` 默认 20）；已接入统一管理面入口与 assembly。
  - **FR-08-06 精选问答接入问答主链路**（`f11b7c7`）：`ChatService` 新增 `curated_qa` 注入，
    `ask`/`ask_stream` 在检索生成前优先匹配当前 active 且未过期的精选问答（命中时跳过检索/模型，
    仍走敏感词策略、答案与引用持久化、计量与审计，审计 payload 新增 `source=curated_qa`）；
    `build_chat_service_from_env` 已注入；`_persist_answer` 对空 chunk_id/doc_id 写 NULL。
  - **进度文档**（`5c3dfe0`）：`docs/progress.md` 已更新为 445 单测 / 50 集成。
  - ECC `tdd-workflow` 证据报告：`docs/tdd-admin-app.md`、`docs/tdd-conflict-detection.md`、
    `docs/tdd-curated-qa-chat.md`。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 统一管理面用单一前缀 `/admin` 直接转发给第一个子 app | 子 app 各自返回 404，无法组合；改为按完整路径规则表分发并让 documents 优先处理 `/admin/sources/{id}/takedown` |
| 冲突检测直接对全文做相似度 | 极性词（可以/禁止）会显著拉低短句 bigram 相似度导致漏检；改为先把极性词/数字归一化为占位符再做相似度，并分别判定极性/数值冲突 |
| 精选问答只实现管理 CRUD 不接主链路 | 标准答案无法对外生效；已接入 `ask`/`ask_stream`，未审核或过期条目回退检索 |
| 精选问答引用强制写 chunk_id 空串 | `citations.chunk_id` 有 FK，空串会违反外键；改为持久化时空串转 NULL |
| 测试里在 async 测试函数中调用同步 `Database.execute` | `asyncio.run` 不能嵌套事件循环；集成测试统一用同步测试函数 + `asyncio.run`（与既有集成测试一致） |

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
# 可选：管理面统一导航页（当前配置/诊断/用量为独立 UI 路径）
.venv/bin/pytest -m "not integration" -q
.venv/bin/pytest -m integration -q
```

- 剩余候选：管理面统一导航页（可选）；Q-16 评测集到位后标定融合权重/Top-K/重排；
  PRD 其余 Phase 2/3 预留项需先确认优先级（N-1/N-2/N-3/N-4 等本期不做）。
- 本轮新增文件均已通过 `ruff check`；`mypy` 尚未对全量新增文件跑。

## 5. 本次会话未解决的疑问

- `mypy` 全量仍未跑；新增文件若接入 CI 需确认 strict 模式类型检查通过。
