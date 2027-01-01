# 专家模式盘点与深度修复实施记录（2026-12-26）

- **对应设计文档**：`docs/design/expert-live-fixes-20261226.md`
- **基线版本**：`20261225-131225-822d7a`（`manifest_sha256=3505d3e80e1d87ed3af24c005d6b98645b7fdaed781a2c3b88347f616cc4e827`）
- **上线版本**：`20261225-195111-1c4a3b`（`manifest_sha256=aafd8395c007410ec575a00cce514c6e90984676e3dfa9f17634a455db7af353`，7 个受管目标文件，679 个未变）
- **状态区分**：
  - **已设计**：`docs/design/expert-live-fixes-20261226.md`
  - **已实现**：7 个受管目标文件 + 回归测试 `tests/test_expert_live_fixes_20261226.py`
  - **已验证**：隔离全量验证（2,107 项 Python 测试 + 8 组核心 Playwright/Node UI 套件，0 失败）+ 20/20 本地/公网核验 + 真实 Chrome Computer-Use 线上 3/3 闭环复测
  - **已部署**：`https://greenagent.top`（本地 `127.0.0.1:8001` + Cloudflare 命名隧道常驻托管，`restarts={server: 0, tunnel: 0}`，`data-prod` 保留 25 库热备）

---

## 1. 实际改动清单（7 个受管文件）

1. **`src/agent/travel/handler.py`（P0）**：
   - 新增 `_candidate_prompt()`：在多轮补槽收齐后触发首次日程生成时，基于已合并任务目标与确认条件合成完整生成 prompt，明确要求输出 `schema_version=1` JSON 行程候选，不再把裸补槽词（如 `"北京南站"`）直接发给模型。
   - 新增首次生成有界 1 次严格 JSON 重试（受 `run.budget.model_calls < max_model_calls`、`reserve_model_call()` 与 `checkpoint_current_run()` 约束；保留对传统 `## 第N天` Markdown 兼容与 fail-closed 不编造 POI 守卫）。
2. **`src/agent/travel/skills/catalog.py`（P1）**：
   - `TravelPreferenceRankerSkill.run()` 调用 `_render_routes` 与 `_route_advice` 时透传 `excluded_modes=excluded`，并在 `cycling`/`bike` 已排除时将第 3 个快捷回复芯片切换为 `"改按低排放优先"`。
3. **`src/agent/travel/route_handler.py`（P2）**：
   - 修复 `render_confirmed_route_message` 中缺失值双重前缀（`费用 费用未知` → `费用未知`、`碳排 碳排暂不可核验` → `碳排暂不可核验`）。
4. **`src/agent/turn_memory.py`（P1）**：
   - 扩展 `history_subject()` 覆盖 `刚才|刚刚|前面|上轮|上一轮|说的` 与 `几`，使纯回忆问句准确命中 `personal_history_only()`。
5. **`src/agent/core.py`（P1）**：
   - 补齐模块级 `import re`（修复此前 `_is_pure_recall` 抛 `NameError` 被静默吞掉的根因）；将 `_is_pure_recall` 前置，统一门控 `execution_plan`、`reflexion` 与 `behavior_scaffold`。
6. **`src/agent/html_reporter.py` 与 `src/agent/templates/energy_plan_report.html`（P2）**：
   - 新增 `_format_generated_at()` 将 UTC ISO 时间戳格式化为东八区 `YYYY-MM-DD HH:MM`；
   - `build_field_cards()` 将 `priority` 中文化（`money` → `省钱优先` 等）；
   - `三种重点对比` 默认激活标签与初始可见面板按用户优先级映射 `default_variant`（`easy` / `money` / `carbon`）。

---

## 2. 验证与上线结果

- **隔离全量验证**（`python d:\green-agent\.dev-run\expert1226\check.py`，离线隔离 `DATA_DIR`、`ENV_FILE=empty.env`、`HF_HUB_OFFLINE=1`）：
  - `primary_a`：790 passed；`primary_b`：869 passed（合计 primary **1,659 passed**）
  - `related`：**118 passed**
  - `company`（`AGENT_COMPANY=on`）：**330 passed**
  - 8 组核心 Playwright/Node UI 套件（`expert_energy_report_1220`、`travel_report_final_gate_20261211`、`travel_map_ui`、`itinerary_map_ui_20261029`、`chat_feedback_notes_ui`、`memory_continuity_ui_20261219`、`choice_first_ui`、`staged_ux_studio_ui_20261218`）：**8/8 passed**
- **受管发布与 20/20 核验**（`scripts/publish_expert1226.py`）：
  - `preflight` → `apply`（25 库热备，`run_id=2a119bdbc28f49a6a78f25698ef5dd17`）→ 常驻托管守护进程启动 → `verify` **20/20 `all_ok=true`**，`restarts={server: 0, tunnel: 0}`。
- **真实 Chrome Computer-Use 线上闭环复测（`https://greenagent.top`，全程 0 console errors / 0 warnings / 0 failed requests）**：
  1. **南京一日游 3 轮补槽（P0）— PASS**：`我要去南京一日游` → `明天` → `北京南站`，第 3 轮正常生成 3 站南京第 1 天行程地图与交通方案（含中山陵景区、明孝陵博物馆等候选 + `首程 · 北京南站 → 南京 · 3 种走法`），彻底消除 `第1天还没有安排地点`。
  2. **首轮骑行排除 + 确认文案（P1 + P2）— PASS**：`明天上午从北京南站去故宫，帮我规划低碳出行，今天不想骑行`，正文确认 `已按你的要求排除：骑行。`、列表与提示无骑行、快捷芯片切换为 `改按低排放优先`；确认自驾后显示干净的 `费用未知`。
  3. **纯回忆问答静默（P1）— PASS**：`我刚才说的我家几口人，月电费多少？` 准确召回 `家庭 3 人，月电费 260 元`，且不再附带 `行动执行意图卡` 与 `调整方案和查看进度`。

---

## 3. 限制与回退

- **未改动范围**：Jev 模型/阈值、检索排序权重、城际碳排比较口径（`comparable_carbon.py`）、论文文件与其他未提交工作区文件均未触碰；本轮验收仅证明技术链路与交互可用，不推导自然人行为减排收益。
- **回退命令**：`python d:\green-agent\scripts\publish_expert1226.py rollback`（回退至 `20261225-131225-822d7a`）。
