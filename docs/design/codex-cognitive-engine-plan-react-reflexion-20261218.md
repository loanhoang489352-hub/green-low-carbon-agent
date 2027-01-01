# Codex 级三范式灵活认知引擎：Plan-and-Execute + ReAct + Reflexion 与反思进化设计（2026-12-18）

## 1. 目标与只读审计依据

用户反馈：当前 Agent 虽然已具备知识库、记忆、沙箱、技能包和理论透视面板，但**整体任务执行灵活性仍不够高**，要求将其提升至对标 Codex 的灵活自主水平，并明确提出：**不光使用 ReAct，必须补齐 Plan-and-Execute（全局计划与动态重规划）、ReAct（并行工具与中途发现/纠偏）、Reflexion（回合内自评修订与跨回合反思进化）**。

只读代码审计（2026-12-18，核查 `src/agent/core.py`、`tool_dispatcher.py`、`skill_router.py`、`reflector.py`、`experience.py`、`system_prompt.py`）定位到 **6 项导致 Agent 显得“不够灵活”的根本瓶颈**：

| 瓶颈 | 代码证据 | 表现 |
|---|---|---|
| B1. 85%+ 对话绕开工具循环 | `src/agent/core.py:1390` 仅当 `demand.act == "advise" and demand.domain == "general"` 才进 `chat_react` | 政策测算、电价/国补计算、多域混合问询落入单次 RAG-LLM，根本调不到 5 个 MCP 领域工具和计算能力 |
| B2. 缺少全局计划与动态重规划 | `src/agent/planner/planner.py` 未接入 `chat_react`；`run_react_loop` 仅 `max_steps=4` 的短视野贪心循环 | 复杂多步任务没有显式全局计划（Global Plan），某步失败或数据缺失时不会动态改道（replan） |
| B3. 缺少中途工具解锁与沙箱计算工具 | `ProgressiveSkillRouter` 按正则锁死 `allowed_names`；`sandbox_runtime.py::run_isolated_python_calc` 未注册为工具 | 只要关键词漏匹配就被硬拒（`TOOL_NOT_EXPOSED`）；涉及回本周期、峰谷电费对比、碳排组合算术时只能靠大模型心算 |
| B4. 反思未形成跨回合进化闭环 | `src/agent/reflector.py` 只做单次草稿自评；`experience.py` 仅预置 2 条硬编码 `LESSONS` 且几乎不随任务演进 | 失败教训和有效工具组合不会沉淀到跨回合经验库，同类复杂任务每次从零摸索 |
| B5. ReAct 分支丢弃多工具综合与论文理论 | `core.py:2260` 调完 `travel_planning` 后用 `_render_routes` 整段覆写 LLM 的多工具总结；`core.py:2287` 返回的 `personalization_info` 丢弃了信念账本与知行支架 | 复合任务成果被覆盖，且前端看不到全局计划、反思过程与论文理论透视 |
| B6. 工具循环无增量流式与错误纠偏提示 | `chat_react` 未传 `on_delta`，且工具失败时未向模型返回可执行的备选工具引导 | 用户长时间干等转圈，且工具失败后模型容易直接放弃而不是换路径取证 |

## 2. Codex 级三范式融合架构设计

在严格保留既有身份隔离、防幻觉证据门禁、碳核算边界、隐私脱敏、TravelHarness 6 门禁及节能硬守卫的前提下，构建 **Tri-Paradigm Adaptive Cognitive Engine**：

```
User Turn
   │
   ▼
[1. Adaptive Complexity & Flexibility Gate]
   ├─ 纯单域节能规划/补槽 → EnergyHandler (保持原合同与全部回归)
   ├─ 纯单域出行导航/多日行程 → TravelHarness 7-Skill + 6-Gate (保持原合同)
   └─ 复合/测算/对比/政策精算/跨工具咨询/开放建议 → Codex 三范式认知引擎
           │
           ├── Phase 1: Global Plan (Plan-and-Execute)
           │     • 读取跨回合 Reflexion 经验库 (用户隔离 Top-3)
           │     • 生成结构化 GlobalPlan (goal, paradigm, ordered PlanSteps + depends_on)
           │     • 实时写入 Trace 并支持执行失败时动态 Re-Plan（插入补救步骤）
           │
           ├── Phase 2: Guided ReAct Execution (max_steps=8, parallel tool fan-out)
           │     • 并行派发独立工具批次 (MCP 电价/国补/碳普惠/本体 + 知识检索 + 联网搜索 + 画像 + 出行)
           │     • 内置沙箱 Python 精算工具 `sandbox_python_calc`（Win32 Job Object / -I 隔离）
           │     • 中途动态工具解锁元工具 `discover_tools`（突破正则锁死，按需解锁任意注册工具）
           │     • 失败自愈提示（工具失败或空召回时向模型注入可执行备选工具建议）
           │     • 增量流式输出 `on_delta`
           │
           └── Phase 3: Reflexion & Cross-Turn Evolution
                 • 回合内 Reflexion（质量+计划完成度+数值扎根审查，最多 1–2 轮工具补调与修订）
                 • 跨回合 Reflexion 进化库 (`reflexion_memory.db`，按 user_id+domain 隔离，
                   PII 脱敏、防注入包络、验证命中率与衰减机制、绝不覆盖安全/事实硬守卫)
                 • 完整输出 `execution_plan` + `reflexion` + `belief_projection` + `behavior_scaffold`
```

## 3. 具体模块与改动范围

1. **新增 `src/agent/tools/meta_tools.py`**：
   - `SandboxPythonCalcTool`（`name="sandbox_python_calc"`）：把已验证的 `sandbox_runtime.run_isolated_python_calc` 封装为标准 `BaseTool`，支持精确计算回本年限、峰谷电费差、阶梯电价、多举措叠加碳排与预算敏感性（超时≤4s、严禁网络/文件系统写入/危险导入、结果带 `computed_in_sandbox: true`）。
   - `DiscoverToolsTool`（`name="discover_tools"`）：列出当前已注册但尚未暴露给本轮的候选工具及签名，配合 `tool_dispatcher.py` 的动态解锁钩子，允许模型在 ReAct 中途按需解锁任意领域/MCP 工具，同时不破坏 `ProgressiveSkillRouter` 的初始精简率（≥50%）。
2. **新增 `src/agent/reflexion_store.py`**：
   - `ReflexionMemoryStore`（SQLite WAL，`DATA_DIR / "reflexion_memory.db"`）：按 `(user_id, domain)` 存储 PII 脱敏后的结构化口头反思经验（`lesson_id, domain, trigger_pattern, lesson_text, tool_pattern, outcome, hit_count, success_count, confidence, updated_at`）。
   - 提供 `recall(user_id, query, domain, limit=3)`（关键词+置信度+衰减评分）、`record_episode(...)`（去重合并与成功率更新）、`summarize_evolution(user_id, domain)`（前端可观测进化摘要）以及 `clear_user(user_id)`。
   - **安全红线**：仅保存结构化短经验（≤240 字，先经 `mask_pii_in_dict`），注入提示词时包在只读经验护栏中，永不绕过工具事实核验或画像确认门禁。
3. **新增 `src/agent/cognitive_engine.py`**：
   - `PlanStep`、`GlobalPlan`、`ReflexionSummary` 数据结构与 `CognitiveOrchestrator`。
   - **Plan-and-Execute 全局计划器**：支持确定性快速分解 + 可选轻量模型细化；按任务复杂度自动判定范式（`react` vs `plan_execute_reflexion`），生成 2–6 步清晰全局计划，并在执行后根据实际工具成败自动标记 `done / failed / replanned`（若触发纠偏或补调工具，自动插入 `replanned` 步骤）。
   - **执行协调与 Reflexion 演进**：整合 `run_react_loop`（含中途动态工具解锁、失败备选建议、`on_delta` 最终答复流式推送）+ `reflect_and_revise`（扩展计划覆盖度校验）+ 写入/召回 `ReflexionMemoryStore`。
4. **增强 `src/agent/tool_dispatcher.py`、`src/agent/reflector.py`、`src/agent/skill_router.py`、`src/agent/system_prompt.py`、`plugins/core_tools.py`**：
   - `tool_dispatcher.py`：支持 `discover_tools` 动态扩充当前轮次 `allowed_names` 与 OpenAI `tools` 声明；工具失败时在 `role="tool"` 回执中附带简洁 `recovery_hint`；支持 `on_delta` 输出流；默认 `max_steps` 放宽支持至 `8`（兼容调用方传参）。
   - `reflector.py`：支持传入 `plan_steps` 检查全局计划是否全覆盖，并返回结构化 `lesson` 供跨回合反思进化沉淀。
   - `skill_router.py`：为 `carbon_accounting` / `policy_knowledge` / `energy_planning` 关联 `sandbox_python_calc` 与已注册的 `mcp_green_domain_server_*` 工具；在 `ProgressiveSkillRouter` 保持现有 50%+ 精简指标的前提下支持 `include_discover_meta=True`（由 `chat_react` 显式开启，不影响现有单测）。
   - `system_prompt.py`：升级 ReAct 指导规则，引导模型遵循「先看全局计划 → 独立工具并行调用 → 算术交给 `sandbox_python_calc` → 缺工具调 `discover_tools` → 遇阻自动换工具补查」的 Codex 式灵活思维。
   - `plugins/core_tools.py`：注册 `SandboxPythonCalcTool` 与 `DiscoverToolsTool`。
5. **升级 `src/agent/core.py`**：
   - 增加清晰的灵活性升级判定 `_should_escalate_to_cognitive_engine(message, demand, intent_result)`：对于含多目标/精算对比/国补峰谷测算/跨工具组合分析的 `explain` 或 `advise` 请求（非纯单域固定表单/纯路线/纯家庭方案），自动进入 `chat_react` 三范式认知引擎，而不再被困在单次 RAG 或旧 `langgraph_agent` 分支。
   - `chat_react` 接入 `CognitiveOrchestrator`（`max_steps=8`、动态工具解锁、全局计划、Reflexion 反思与跨回合进化、`on_delta` 流式），保留多工具综合回答（不再粗暴用 `_render_routes` 覆写跨工具分析，而是规范拼接核验路线卡片 + 保留 `tool_result`），并补齐 `belief_projection`、`behavior_scaffold`、`execution_plan`、`reflexion` 写入 `personalization_info`。
6. **前端可视化（`web/theory-showcase.js` + `web/index.html`）**：
   - 在 `TheoryShowcase` 顶部新增紧凑的 **「Codex 认知引擎 · 全局计划与反思进化」** 区块（当 `personalization.execution_plan` 或 `personalization.reflexion` 存在时展示）：
     - 范式徽章（`Plan-and-Execute + ReAct + Reflexion`）、全局步骤勾选清单（支持 `✓ 完成` / `↻ 动态重规划` / `! 降级` 状态）、实际工具调用与并行数；
     - Reflexion 自评结果 + 本轮引用的历史反思经验数与新沉淀经验提示。
   - 缓存版本升至 `theory-showcase.js?v=20261218.3`。

**严格不触碰**：Jev 上游配置/阈值/模型（待用户确认 J1–J4）；工作区无关未提交改动（`short_term.py`、`commands.py`、`sources.json`、`update_log.json`）；`greenagent.top` 域名/隧道/DNS/8001 与既有生产用户数据。

## 4. 验证与验收标准

1. **专项单测**（`tests/test_codex_cognitive_engine_20261218.py`）：
   - `SandboxPythonCalcTool` 精确回本算术 + 危险代码拦截；
   - `DiscoverToolsTool` + `run_react_loop` 中途动态解锁未初始暴露工具并成功执行；
   - `CognitiveOrchestrator` 端到端验证：生成 GlobalPlan → 并行多工具执行 → 工具失败触发动态 `replanned` 步骤 → Reflexion 修订 → 经验写入 `ReflexionMemoryStore` → 第二轮同领域任务自动召回历史反思经验（并验证跨用户严格隔离）；
   - `core.py` 灵活性升级门控验证：复合/精算问询进入三范式认知引擎，纯家庭节能与纯出行继续稳走原专属管道。
2. **既有核心回归全量通过**：节能、出行 Harness、路线、四支柱、企业演化、调音台与能力阶梯、技能市场、ReAct 旧单测全部 0 失败。
3. **无头 Edge 浏览器视觉验证**：渲染包含 `execution_plan`（含 `replanned` 步骤）与 `reflexion` 的聊天消息，确认 1280px & 390px 零报错零溢出并人工核验截图。
4. **受管发布与公网双端核验**：热备全部生产 SQLite 库、校验所有非目标文件 SHA256 不变、上线 `https://greenagent.top` 并验证公网资源 SHA256 与 `/api/ready`。

## 5. 回退方案

- 环境变量即时开关：`GREEN_AGENT_COGNITIVE_ENGINE=0` 一键退回原有 `run_react_loop` 与单次 RAG 路径。
- 发布回退：恢复 `.public-run/release.json` 指向 `20261218-085902-b79423` 并重启受管监督器。
