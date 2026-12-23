# TDD 证据：FR-14-01/02 备案适用性判定与材料输出

- 测试命令：`.venv/bin/pytest tests/governance/test_ai_filing.py tests/api/test_admin_filing.py -q`

| 阶段 | 提交 | 结果 |
| --- | --- | --- |
| RED | `test: FR-14-01/02 备案适用性判定与材料输出测试（RED）` | 收集失败：`kb.governance.ai_filing` 不存在 |
| GREEN | 本次 feat 提交 | 单元/API 7 条通过；全量单测 `474 passed, 2 skipped`；集成 `59 passed`；`ruff check` 通过 |

## 已保证行为

| # | 保证 | 测试 |
| --- | --- | --- |
| 1 | 按公众提供与舆论属性两条件输出 likely_not_applicable / likely_applicable 及理由/清单/免责声明 | `test_filing_assessment_follows_two_conditions` |
| 2 | 材料包含模型清单、语料说明、知识源授权依据/使用范围与安全措施 | `test_filing_materials_include_sources_models_and_security_measures` |
| 3 | 配置更新角色鉴权、字段校验与审计 | 同上 |
| 4 | 管理面 `/admin/compliance/filing` 与 profile 更新、agent 写禁止 | `tests/api/test_admin_filing.py` |
| 5 | 统一管理面入口优先路由 `/admin/compliance/filing` 到 filing 子应用 | `tests/api/test_admin_app.py` |

## 已知范围

- 判定为提示性规则，不替代法务结论；配置存 `service_settings`，无新迁移。
- 材料输出读取 `sources` 表的授权依据/使用范围（FR-14-05）。
