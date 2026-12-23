# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T13:51:19+00:00 |
| HEAD | `65f26ab18241`（本 ck-save 提交后 master 领先该锚点 1 个提交，属预期） |
| 工作区 | 干净 |
| 单元测试 | 实跑：`500 passed, 2 skipped, 63 deselected`（1.02s，无需数据库） |
| 集成测试 | 实跑：`63 passed, 502 deselected`（36.17s，`make up` 后；已应用迁移 0004~0010） |

## 1. 手头这一步

- **FR-07 剩余增强**（`65f26ab`）：
  - 迁移 `migrations/0010_user_favorites.sql` 新增 `user_favorites`（表数 36；Makefile/CI 同步）。
  - `kb/api/user_library.py`：服务端收藏（校验答案提问人或管理角色）与历史
    （原文仅按留存策略展示），`GET/POST /v1/favorites`、`DELETE /v1/favorites/{id}`、
    `GET /v1/history`。
  - `kb/api/sidebar_ui.py`：`GET /sidebar` 坐席侧边栏嵌入组件。
  - `kb/api/channel_outbound.py`：WeCom/DingTalk/Slack 主动回推 sender，
    `build_channel_senders_from_env`（`KB_WECOM_WEBHOOK_URL` / `KB_DINGTALK_WEBHOOK_URL` /
    `KB_SLACK_BOT_TOKEN` / `KB_SLACK_API_BASE`）；webhook 响应新增 `reply_sent/reply_error`，
    未配置 sender 不伪造发送。
  - `kb/api/session_export.py`：`GET /v1/sessions/{id}/export?format=markdown|html`，
    校验会话所有权/管理角色；HTML 可浏览器打印为 PDF。
  - `kb/api/app.py`、`kb/assembly.py` 已接入上述服务；TDD 证据
    `docs/tdd-fr07-remaining.md`；`.kb/decisions.md` 新增 A-42；`docs/progress.md` 更新为
    500 单测 / 63 集成 / 36 表。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 服务端历史默认存提问原文 | 违反 FR-12-16 默认不留存；历史接口只在 `raw_text` 已留存时返回原文，否则显示“未留存”占位 |
| 渠道 webhook 未配置凭据时假装已回推 | 会误导；`reply_sent` 明确 false，配置 sender 后才发送并返回结果 |
| 引入 PDF 渲染库输出 PDF | 当前无依赖、中文字体依赖重；实现 Markdown + 可打印 HTML，由浏览器打印生成 PDF |
| 收藏不校验权限 | 会允许收藏他人答案；通过答案 owner + 管理角色校验 |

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

- 剩余可选：IM 渠道签名校验与真实平台凭据联调；侧边栏与门户前端 E2E；
  FR-10-04/FR-07 新表 Postgres 集成测试补充；FR-14-10（P2）按用户要求暂不做；
  PRD 其余 Phase 2/3 项与 Q-16 阻塞项。

## 5. 本次会话未解决的疑问

- 本轮新增的 `user_favorites`、会话导出仓库仅做了 API/单元测试，未补 Postgres 集成测试。
- 渠道主动回推仅实现 sender 与响应状态，未做平台签名校验。
- 生产环境需应用迁移 `0004`~`0010`。
