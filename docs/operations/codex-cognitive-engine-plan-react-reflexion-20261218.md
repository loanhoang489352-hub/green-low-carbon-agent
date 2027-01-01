# Codex 级三范式灵活认知引擎（Plan-and-Execute + ReAct + Reflexion）实施与上线记录（2026-12-18）

- **对应设计文档**：[docs/design/codex-cognitive-engine-plan-react-reflexion-20261218.md](../design/codex-cognitive-engine-plan-react-reflexion-20261218.md)
- **候选与热备回执**：`.dev-run/codex-cognitive-20261218/candidate_receipt.json`
- **公网核验回执**：`.dev-run/chat-mixer-theory-20261218/live_verification_receipt.json`

## 1. 状态分层（设计 / 已实现 / 已验证 / 已部署）

| 能力模块 | 设计 | 已实现 | 已验证 | 已部署 |
|---|---|---|---|---|
| **Plan-and-Execute 全局计划与动态重规划** | 完成 | `src/agent/cognitive_engine.py`（`GlobalPlan`/`PlanStep`、并行分组、工具失败与中途解锁自动插入 `replanned` 节点、灵活性升级门控） | 5 项新单测 + 176 项回归全过 | 已上线 `20261218-091656-fea398` |
| **Codex 级 ReAct（并行工具 + 中途动态解锁 + 沙箱 Python 精算 + 失败改道）** | 完成 | `src/agent/tools/meta_tools.py`（`sandbox_python_calc`、`discover_tools`）、`src/agent/sandbox_runtime.py`（新增严格 AST 白名单安全门禁拦截 `import os` 等越权）、`tool_dispatcher.py`（`max_steps=8`、并行批次计数、中途扩充 `allowed_names` 与 OpenAI schema、失败 `recovery_hint`、`on_delta` 流式）、`skill_router.py`、`system_prompt.py`、`plugins/core_tools.py`、`core.py` | 沙箱精确回本算术 + `import os` 静态拒绝 + 仅给 `discover_tools` 中途解锁并并行两次调沙箱算术实测通过 | 已上线 `20261218-091656-fea398`（生产日志实证 `13 tools, 7 skills` + 5 MCP 工具在线） |
| **Reflexion 回合内修订 + 跨回合反思进化** | 完成 | `src/agent/reflexion_store.py`（用户隔离 SQLite `reflexion_memory.db`、PII 脱敏、防注入拦截、时间衰减召回与置信度强化）、`reflector.py`（接入 `plan_steps` 覆盖核验与 `lesson` 提炼）、`core.py` 挂载 `execution_plan` / `reflexion` / `belief_projection` / `behavior_scaffold` | 跨回合经验沉淀与同用户召回、跨用户严格零泄漏、提示注入拒收全过 | 已上线 `20261218-091656-fea398` |
| **前端全局执行计划与反思进化透视** | 完成 | `web/theory-showcase.js` 新增 Module 0（范式徽章、全局计划勾选清单、`↻ 动态改道` 高亮、Reflexion 自评与经验库统计条）、`web/index.html`（`theory-showcase.js?v=20261218.3`） | 3 套无头 Edge 浏览器套件全过（1280/390px 零报错零溢出） | 已上线 `20261218-091656-fea398` |

## 2. 实际变更清单（受管发布 12 项运行时目标文件）

- **新增（3 项）**：`src/agent/tools/meta_tools.py`、`src/agent/reflexion_store.py`、`src/agent/cognitive_engine.py`
- **修改（9 项）**：`plugins/core_tools.py`、`src/agent/reflector.py`、`src/agent/tool_dispatcher.py`、`src/agent/skill_router.py`、`src/agent/system_prompt.py`、`src/agent/sandbox_runtime.py`、`src/agent/core.py`、`web/theory-showcase.js`、`web/index.html`
- **未触碰**：Jev 配置/模型/阈值（仍待用户拍板 J1–J4）；工作区无关未提交改动（`short_term.py`、`commands.py`、`sources.json`、`update_log.json`）；`greenagent.top`/隧道/DNS/8001 与既有用户业务数据。

## 3. 测试与验收结果

- **Python 单元测试与核心回归**：**`181 passed, 0 failed`**（含 `test_codex_cognitive_engine_20261218.py` 5 项、`test_chat_mixer_ladder_20261218.py` 12 项、`test_enterprise_evolution_20261217.py` 14 项、`test_thesis_antigravity_upgrade_20261217.py` 15 项、`test_travel_multiskill_harness_20261217.py` 12 项、`test_energy_handler_loop12.py` 25 项、`test_route_handler_loop13.py` 48 项、`test_chat_experience_asset.py` 9 项、`test_skill_market.py` 20 项、`test_p6s17_react_agent.py` 9 项、`test_react_visible_steps_20261211.py` 1 项、`test_agent_experience_20261130.py` 11 项）。
  - **测试拦截的高危安全隐患实录**：首跑单测即暴露 `sandbox_runtime.py` 旧词面黑名单未拦截 `import os` 导致环境变量可读；立即升级为严格 `ast.parse()` 模块白名单（仅放行 `math/statistics/json/decimal/fractions`，拒绝所有 dunder 属性与危险内建函数）后全过。
- **无头 Edge 浏览器套件**：`chat_mixer_theory_ui_20261218.cjs` + `enterprise_ui_reports_20261217.cjs` + `codex_stream_ui_20261217.cjs` 三套全过（验证全局计划卡片、`replanned` 节点与按钮点击）。

## 4. 受管生产发布与双端核验回执

- **基础版本**：`20261218-085902-b79423`
- **当前线上版本**：**`20261218-091656-fea398`**（`run_id=e9136b281f4c4d6b84502366fa196d94`）
- **完整性与热备**：总文件 `656` 个 = `12` 目标文件 + `644` 非目标文件（逐一验证与基线 SHA256 一致）；`manifest_sha256 = 861eb2502f81615315e0fd00d9f193610baee1da978cab659f6c376c463fd2b3`；全部 21 生产 SQLite 库热备至 `data-prod\.maintenance-backups\pre-codex-cognitive-20261218-091656` 且 `PRAGMA quick_check = ok`。
- **双端核验（`all_ok: true`）**：
  - `public_server.py status`：`status=running`、`supervisor_alive=true`、`local_ready=true`、`public_url=https://greenagent.top`、`restarts={server:0, tunnel:0}`。
  - 生产日志确认：`sandbox_python_calc` 与 `discover_tools` 注册成功（`13 tools, 7 skills` + 5 MCP 工具）。
  - 本机与 `https://greenagent.top`：`/api/ready` 200、全部 6 项静态资源（含 `theory-showcase.js?v=20261218.3`）SHA256 100% 匹配、5 项受保护接口匿名 `401`。

### 回退步骤
1. 即时开关降级：`GREEN_AGENT_COGNITIVE_ENGINE=0`；
2. 完整版本回退：停止监督器 → `Copy-Item .dev-run\codex-cognitive-20261218\release.json.prev-20261218-085902-b79423 .public-run\release.json -Force` → 重启监督器。

## 5. 诚实局限与待拍板项
- Jev 路由目前仍受 OpenRouter `HTTP 403` 拖慢（每轮白等 1.4–4.8s），按项目规则严格等待你拍板 [jev-deep-optimization-20261218.md](../design/jev-deep-optimization-20261218.md) 中的 J1–J4 选项后再执行止血与升级；
- 复杂多步推理质量仍受底层大模型（当前生产 `deepseek-chat`）函数调用能力与响应速度上限约束；跨回合反思进化属应用级程序记忆沉淀，不是微调模型权重。
