# 交接检查点 / Checkpoint

| | |
| --- | --- |
| 保存时间 | 2026-12-23T14:10:00+00:00 |
| HEAD | 本提交前工作区含 verification-loop 修复；ck-save 后以 `git rev-parse HEAD` 为准 |
| 工作区 | 干净（ck-save 后） |
| 单元测试 | 实跑：`505 passed, 2 skipped, 66 deselected`（1.26s，无需数据库） |
| 集成测试 | 实跑：`66 passed, 507 deselected`（36.02s，`make up` 后；已应用迁移 0004~0010） |
| 类型检查 | `mypy kb`：`Success: no issues found in 141 source files` |
| Lint | `ruff check .`：All checks passed! |

## 1. 手头这一步

按 ECC `verification-loop` 完成全面质量门禁修复：
- `ruff check .`：修复全部 import 排序/未使用导入（含既有 3 个测试文件），全仓通过；
- `mypy kb`：修复全部 73 条类型错误（含旧文件 `protection.py`/`restore.py`/`retrieval_settings.py`/`rate_limit.py`/`curated_qa.py`/`retriever.py` 等与新增模块），`pyproject.toml` 为可选依赖 `sentence_transformers.*` 添加 `ignore_missing_imports`；
- 修正 `Reranker` 协议统一为 `RetrievedChunk`，修复 `ChatService.ask_stream` 返回类型为 `AsyncGenerator` 与 curated 分支变量重名；
- 全量单测 505 + 集成 66 通过；`docs/progress.md` 已更新为 mypy/ruff 全绿。

## 2. 试过并否决的

| 方案 | 为什么否决 |
| --- | --- |
| 用大量 `# type: ignore` 压掉 mypy | 会掩盖真实类型错误；逐文件修复为 `cast`/显式类型注解/`isinstance` 收窄 |
| 把 `sentence_transformers` 从 ml 依赖移除 | 会破坏可选 [ml] 真实功能；只在 mypy 配置中忽略该可选库缺失 |
| 跳过旧文件的 mypy 错误只修新增文件 | 用户要求 verification-loop 完整门禁；旧文件一并修复且全测试回归通过 |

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

- 可选后续：真实 GPU 调度器消费 FR-16-05 策略；通道真实平台凭据联调；浏览器 E2E；
  FR-14-10（P2）按用户要求暂不做；PRD 其余 Phase 2/3 项需确认优先级。

## 5. 本次会话未解决的疑问

- 代码覆盖率未执行（未安装 coverage/pytest-cov）；当前以测试数量与关键路径测试覆盖为准。
- FR-16-05 `max_index_concurrency` / `query_reserved_capacity_pct` 仍需运行时调度器消费。
