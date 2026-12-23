# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T14:16:15+00:00 |
| HEAD | `d87bb190a8a5`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`511 passed, 2 skipped, 70 deselected`（1.69s，无需数据库） |
| 集成测试 | 实跑：`70 passed, 513 deselected`（63.86s，`make up` 后；已应用迁移 0004~0010） |
| 覆盖率 | 组合覆盖率 88%（12801 statements / 1490 miss） |
| 类型/Lint | `mypy kb` 144 文件 0 error；`ruff check .` 通过 |

## 1. 手头这一步

- **FR-16-05 多副本共享并发租约**（`d87bb19`）：
  - `kb/governance/index_runtime.py` 新增 `SharedLeaseBackend` Protocol 与
    `PostgresSlotLeaseBackend`：用 PostgreSQL advisory lock（`pg_try_advisory_lock(hashtext(key), slot)`）
    尝试 slot 0..max-1；`RuntimeIndexingGate(slot_backend=...)` 下载具跨实例互斥，release 时解锁并关闭连接；
  - 集成测试 `tests/governance/test_index_runtime_integration.py` 验证两个 gate 实例互斥与释放。
- **门户/侧边栏浏览器点击 E2E**：
  - `tests/api/test_channel_smoke_and_browser.py` 增加 Chromium CDP（Node 内置 WebSocket）真实点击
    门户 `/` 与 `/sidebar` 的提问按钮，断言 mock `/v1/ask` 返回的回答与引用渲染；
  - 等待条件改为轮询元素/文本，避免慢机环境抖动。
- 证据文档 `docs/tdd-fr16-runtime-channel-e2e.md` 增补；`docs/deployment.md` 更新
  `slot_backend=PostgresSlotLeaseBackend()` 装配建议；`docs/progress.md` 更新为 70 集成测试。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 并发租约只用进程内 dict | 多副本部署会各算各的导致超并发上限；新增 `PostgresSlotLeaseBackend` 用 advisory lock 共享 slot |
| Chromium E2E 用固定 sleep | 慢机下点击时 DOM 未就绪导致空输出；改为 CDP 轮询元素与答案文本 |
| 为 E2E 引入 Playwright Python | 环境仅有 Playwright 浏览器缓存无 Python 包；用 Chromium CDP + Node 内置 WebSocket 零新增依赖 |

（更早的否决记录见 `git log -p .kb/checkpoint.md`；A-29/A-32/A-33/A-35~A-42 的结论在 `.kb/decisions.md`。）

## 3. 卡住的决策

| 编号 | 问题 | 在等谁 |
| --- | --- | --- |
| A-19 | 真实备份系统/桶策略/凭据与非生产验收环境 | 用户/客户基础设施 |
| E-3 | 备份轮转周期具体取值 | 客户基础设施 + 合规 |
| A-15 | 主体级 `raw_object` 按主体重写原文能力 | 产品/合规 |
| Q-16 | 重排模型与 Top-K 默认值，需真实评测基线 | 算法 |

## 4. 下一步

```bash
git push origin master
.venv/bin/ruff check .
.venv/bin/mypy kb
.venv/bin/pytest -m "not integration" -q
DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/pytest -m integration -q
```

- 已收尾：FR-16-05 多副本并发租约、浏览器交互 E2E、覆盖率 88%、部署自检与文档。
- 剩余主要为外部依赖/可选：真实渠道凭据联调（工具就绪）；真实 GPU 调度器接入；
  FR-14-10（P2，暂不做）；PRD 其他 Phase 2/3 项；Q-16 评测基线标定。

## 5. 本次会话未解决的疑问

- `PostgresSlotLeaseBackend` 每个租约持有独立数据库连接直到 release，长时间索引需关注连接池容量。
- 浏览器 E2E 依赖本机 Chromium 缓存与 Node；CI 环境需提供或跳过。
- 生产需应用迁移 `0004`~`0010` 并运行 `python -m kb.deploy_check`。
