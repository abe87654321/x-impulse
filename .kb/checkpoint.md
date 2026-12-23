# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T14:11:30+00:00 |
| HEAD | `08fd56550938`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`511 passed, 2 skipped, 68 deselected`（1.78s，无需数据库） |
| 集成测试 | 实跑：`68 passed, 513 deselected`（39.86s，`make up` 后；已应用迁移 0004~0010） |
| 覆盖率 | 组合覆盖率 **88%**（12801 statements / 1490 miss，24 文件 100%） |
| 类型/Lint | `mypy kb` 144 文件 0 error；`ruff check .` All checks passed |

## 1. 手头这一步

按推荐优先级 1→2→3 全部完成：

1. **FR-16-05 运行时门禁**（`08fd565`）：
   - `kb/governance/resource_isolation.py` 增加 `IndexingLease` 与 `IndexingGate.acquire`，
     `ResourceIsolationService.acquire` 返回 no-op 租约；
   - `kb/governance/index_runtime.py`：`RuntimeIndexingGate` 消费
     `max_index_concurrency`（进程内并发租约，满额拒绝）与
     `query_reserved_capacity_pct`（`SystemLoadQueryCapacityProbe` 以 load_per_core*100
     近似查询占用，超过 `100-reserved` 拒绝）；`IndexingPipeline` run/index_ref 获取并在
     finally 释放租约，拒绝时抛 `IndexingDeferredError` 交给调度器。
2. **渠道真实联调工具 + 浏览器 E2E**：
   - `kb/channel_smoke.py` CLI（凭据就绪检查 + `--send` 实际回推）单测覆盖；
   - `UrllibOutboundTransport` 本地 HTTP 服务测试（真实 POST JSON 与平台 errcode 失败）；
   - `tests/api/test_channel_smoke_and_browser.py` 使用本地 Chromium headless 加载门户并断言
     服务端历史/收藏渲染（`--headless --dump-dom`），无 Chromium 时跳过。
3. **覆盖率与部署收尾**：
   - `pyproject.toml` dev 依赖新增 `coverage>=7.4` 与 `[tool.coverage.run] source=["kb"]`；
     单测+集成合并覆盖率 88%；
   - `kb/deploy_check.py`：环境配置成对校验（审计加密/S3/KMS/渠道/Qdrant）与数据库表数 36
     及关键迁移表检查；CLI `python -m kb.deploy_check`；
   - 新增 `docs/deployment.md`（迁移、组合根注入、渠道环境变量、质量门禁）并登记到 SETUP.md；
   - TDD 证据 `docs/tdd-fr16-runtime-channel-e2e.md`。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 并发限制用进程全局 `asyncio.Semaphore` 且无租约释放 | pipeline 需要在 run/index_ref 结束时释放；改为 `IndexingLease.release()`，拒绝时立即释放并抛 `IndexingDeferredError` |
| 查询负载保护硬编码 50% | 采用策略 `query_reserved_capacity_pct` 计算允许上限，管理员可调 |
| 浏览器 E2E 引入 Playwright Python 包 | 环境中已有 ms-playwright Chromium 缓存但无 Python 包；用 `chromium --headless --dump-dom` + 本地 mock HTTP 服务即可验证门户 JS 与接口渲染，无需新增依赖 |
| 部署检查只写文档不校验 | 配置错误（审计加密只配一半/S3 凭据不全）到运行时才炸；改为 `kb/deploy_check.py` 可执行自检 |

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
DATABASE_URL=postgresql://kb:dev@localhost:5433/kb .venv/bin/python -m kb.deploy_check
```

- 剩余多为外部依赖/可选：真实渠道凭据联调（工具就绪）；真实 GPU 并发调度接外部调度器；
  FR-14-10（P2）按用户要求暂不做；PRD 其他 Phase 2/3 项需确认优先级；
  Q-16 评测集到位后标定融合权重/Top-K/重排。

## 5. 本次会话未解决的疑问

- `RuntimeIndexingGate` 并发租约是进程内实现；多副本部署若无共享调度器，仍可能超过全局并发上限
  （需外部调度器/分布式锁接入 `max_index_concurrency`）。
- 门户浏览器 E2E 仅覆盖首页加载历史/收藏渲染，未覆盖提问点击交互与侧边栏。
- 生产环境需应用迁移 `0004`~`0010` 并运行 `python -m kb.deploy_check`。
