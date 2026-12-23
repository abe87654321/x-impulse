# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T14:02:11+00:00 |
| HEAD | `6b9567413954`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`505 passed, 2 skipped, 66 deselected`（1.27s，无需数据库） |
| 集成测试 | 实跑：`66 passed, 507 deselected`（34.56s，`make up` 后；已应用迁移 0004~0010） |

## 1. 手头这一步

按推荐优先级 1→2→3 完成：

1. **集成测试补强**：
   - `tests/api/test_user_library_integration.py`：收藏/历史 Postgres 持久化与所有权；
   - `tests/api/test_session_export_integration.py`：会话导出 Postgres 查询/权限；
   - `tests/governance/test_operations_dashboard_integration.py`：运营看板 SQL 指标与检索失败 Top-N。
2. **FR-07 渠道签名校验 + 门户接服务端历史/收藏**：
   - `kb/api/channels.py` 新增 `verify_channel_signature`（WeCom SHA1、
     DingTalk HMAC-SHA256 base64、Slack v0 HMAC + 时间戳窗口；仅配置密钥时启用）；
   - webhook 处理器先验签再解析 JSON，签名错误返回 401；`build_app_from_env` 传入环境密钥；
   - `kb/api/portal_ui.py` 门户调用 `/v1/history`、`/v1/favorites` 同步服务端历史/收藏。
3. **FR-16-05 索引侧资源隔离策略**：
   - `kb/governance/resource_isolation.py`：`ResourceIsolationService`（配置存
     `service_settings` 键 `resources.index_gpu_window`：enabled/window_start/window_end/
     max_index_concurrency/query_reserved_capacity_pct；`admit` 判定窗口与下次窗口时间）；
   - `IndexingPipeline` 新增 `index_gate`，窗口外抛 `IndexingDeferredError`（调度器延后，不 sleep）；
   - 管理面 `kb/api/admin_resource_isolation.py`：`GET/PUT /admin/settings/resource-isolation`；
     `admin_app.py`/`assembly.py` 已接入。
   - 证据文档 `docs/tdd-fr07-fr16-followup.md`；`docs/progress.md` 更新为 505 单测 / 66 集成。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 窗口外让 pipeline sleep 等待 | 违反 I-9（连接器/流水线不自行 sleep 重试，重试归调度器）；改为抛 `IndexingDeferredError` |
| 未配置渠道密钥也强制验签 | 会让开发/测试环境无法接收 webhook；改为配置密钥才校验，并在文档明确 |
| 门户继续只用 localStorage | FR-07-08 要求服务端历史/收藏；门户改为调用 `/v1/history`、`/v1/favorites`，localStorage 仅降级缓存 |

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
.venv/bin/pytest -m "not integration" -q
.venv/bin/pytest -m integration -q
```

- 剩余可选：真实 GPU 并发调度需接运行时调度器；渠道主动回推平台真实凭据联调；
  FR-14-10（P2）按用户要求暂不做；`mypy` 全量；PRD 其他 Phase 2/3 项需确认优先级。

## 5. 本次会话未解决的疑问

- FR-16-05 `max_index_concurrency` / `query_reserved_capacity_pct` 当前仅作为配置与策略输出，
  实际并发限流/GPU 优先级需运行时调度器消费该策略。
- 门户前端与服务端历史/收藏仅 API/静态页面断言，未做浏览器 E2E。
- 生产环境需应用迁移 `0004`~`0010`。
