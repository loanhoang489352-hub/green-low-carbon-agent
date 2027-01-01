# 专家模式盘点：多轮出行补槽、首轮骑行排除、纯回忆静默与节能报告深度修复方案（2026-12-26）

- **日期**：2026-12-26（对应 2026-12-25 晚间最新线上会话 `f46e6f3d-bcd` 与 Computer-Use 复测留痕）
- **基线版本**：`20261225-131225-822d7a`（`manifest_sha256=3505d3e80e1d87ed3af24c005d6b98645b7fdaed781a2c3b88347f616cc4e827`）
- **状态**：已设计（待实施、验证、受管发布与线上复测）
- **严格不改动范围**：Jev 模型/阈值与路由配置、检索排序权重/模型、城际碳排比较口径（`comparable_carbon.py`）、论文文件、其他无关未提交工作区文件。

---

## 1. 目标与脱敏证据

基于 `data-prod` 只读审计与 `https://greenagent.top` 真实 Chrome Computer-Use 闭环复测，共盘点出 **5 类可确定复现的线上缺陷**：

1. **[P0] 多轮出行补槽后首次行程生成失败（`第1天还没有安排地点`）**
   - 证据：会话 `f46e6f3d-bcd`（`sr_3_bUutP_bhVH2RqngUg8Z2pY`），用户依次输入「目的地一日游」→「明天」→「北京南站」。第 3 轮收齐全部条件后，`ItineraryHandler.propose()` 将裸补槽词 `"北京南站"` 直接作为 `user_input` 发给 DeepSeek，模型仅输出 `completion_tokens=16` 的短文本（非 JSON），`looks_structured()` 为 `False` 且无重试，落入 `legacy_compatibility` 解析出 `places_requested=0`、`unplanned_days=1`，用户被卡在 `第1天还没有安排地点`。
2. **[P1] 首轮出行输入内嵌排除词（`今天不想骑行`）在 Markdown/提示/芯片透出**
   - 证据：`RouteHandler` 已正确提取并排除 `cycling`，但后续 `TravelPreferenceRankerSkill.run()`（`src/agent/travel/skills/catalog.py:340-350`）重排并覆写 `ctx.response.message` 和 `suggestions` 时漏传 `excluded_modes=excluded`，且硬编码第 3 个快捷芯片为 `"今天不想骑行"`。
3. **[P1] 纯历史回忆问答仍触发公域 RAG 并附带 `行动执行意图卡` 与 `任务进度与核对`**
   - 证据：`src/agent/core.py` 缺少模块级 `import re`，导致 `_is_pure_recall` 的 `re.search(...)` 抛出 `NameError` 被 `except Exception` 静默吞掉；`src/agent/turn_memory.py:170` 的 `history_subject()` 未覆盖 `刚才/刚刚/前面/上轮/上一轮/说的` 与 `几`；且 `core.py:2729-2732` 在 `_is_pure_recall` 之前无条件写入 `pinfo["execution_plan"]` 与 `pinfo["reflexion"]`。
4. **[P2] 确认路线文案双重前缀（`费用 费用未知` / `碳排 碳排暂不可核验`）**
   - 证据：`src/agent/travel/route_handler.py:579-587` 拼接 `费用 {fare}` 与 `碳排 {carb}`，在缺失值分支本身带前缀导致重复。
5. **[P2] 家庭节能 HTML 报告 3 项可读性与对齐打磨**
   - 证据：`generated_at` 直接显示原始 UTC ISO 时间戳（如 `2026-12-25T13:23:39.615305Z`）；`画像字段溯源` 的 `priority` 显示英文 `money`；`三种重点对比` 默认选中硬编码为 `easy`（`少折腾优先`），未与用户所选 `省钱优先`/`减碳优先` 对齐。

---

## 2. 受管改动范围（7 个目标文件）

1. `src/agent/travel/handler.py`
   - 新增 `_candidate_prompt(work)`：当非编辑态且当前轮消息为补槽短回复（与 `work.task['goal']` 不同或仅为填表项）时，基于已确认结构化字段（`goal`、`base_city`、`duration_days`、`origin`、`trip_date`、`work.confirmed`）合成完整生成提示，明确要求仅输出 `schema_version=1` JSON 行程候选；单轮完整输入与编辑态保持原样。
   - 在首次生成（`not work.selection_only and not work.editing and 'proposal' not in work.model`）未通过 `looks_structured` 且不含可提取景点，或 `parse_proposal` 抛出 `ProposalError` 时，增加**至多 1 次严格 JSON 重试**（严格受 `run.budget.model_calls < max_model_calls`、`reserve_model_call()` 与 `checkpoint_current_run()` 约束；若重试仍失败则保持现有 fail-closed，不编造 POI）。
2. `src/agent/travel/skills/catalog.py`
   - `TravelPreferenceRankerSkill.run()` 调用 `_render_routes` 与 `_route_advice` 时传入 `excluded_modes=excluded`，并在 `cycling`/`bike` 已排除时将第 3 个快捷回复切换为 `"改按低排放优先"`。
3. `src/agent/travel/route_handler.py`
   - 修复 `render_confirmed_route_message` 中 `费用 费用未知` 与 `碳排 碳排暂不可核验` 双重前缀。
4. `src/agent/turn_memory.py`
   - 扩展 `history_subject()` 正则，覆盖 `刚才|刚刚|前面|上轮|上一轮|说的` 与 `几`，使纯回忆问句正确命中 `personal_history_only()`（同时避免无意义的公域 RAG）。
5. `src/agent/core.py`
   - 补充模块级 `import re`；将 `_is_pure_recall` 计算前置至 `execution_plan` / `reflexion` 写入之前，并统一门控 `execution_plan`、`reflexion` 与 `behavior_scaffold`。
6. `src/agent/html_reporter.py`
   - 新增 `_format_generated_at(raw)` 将 UTC ISO 时间戳转为东八区 `YYYY-MM-DD HH:MM`；
   - `build_field_cards()` 中文化 `priority` 字段（`money` → `省钱优先` 等）；
   - `render_energy_plan()` 计算 `default_variant`（由 `plan/profile` 优先级映射到 `easy` / `money` / `carbon`）传入模板上下文。
7. `src/agent/templates/energy_plan_report.html`
   - `三种重点对比` 默认激活标签与初始可见面板改用 `default_variant|default('easy')`，并在前端初始化脚本中按 `data.default_variant` 同步状态。

---

## 3. 验证与回退方案

- **单元测试**：新增 `tests/test_expert_live_fixes_20261226.py`，覆盖全部 5 类缺陷（多轮补槽合成 prompt + 非 JSON 1 次重试、首轮 `今天不想骑行` 经由 `TravelPreferenceRankerSkill` 重排不透出骑行、`费用未知` 无重复前缀、`我刚才说的我家几口人，月电费多少？` 命中 `personal_history_only` 且不附带意图卡/执行计划、节能报告时间戳/优先级中文化/默认对比标签）。
- **隔离全量验证**：构建 manifest 绑定候选包，离线隔离运行完整 Python 与 Node/Playwright 套件（不触碰 `data-prod`）。
- **受管发布与线上复测**：`scripts/publish_expert1226.py` 执行 `build` → `preflight` → `apply`（含热备）→ 常驻托管拉起 → `verify`（20/20 本地+公网校验）→ 真实 Chrome Computer-Use 复测「南京一日游 3 轮补槽」「首轮不想骑行」「纯回忆问答」「家庭节能报告」。
- **回退命令**：`python d:\green-agent\scripts\publish_expert1226.py rollback` 回退至 `20261225-131225-822d7a`。
