# AI 初创公司模式 Sprint 1：真实体验驱动的 Agent 效能、路由、语义与前端深度优化方案（2026-12-26）

- **方法论框架**：Nielsen 10 大可用性原则 + Jobs-to-be-Done (JTBD) + 渐进式披露（Progressive Disclosure）+ Anthropic *Building Effective Agents*（快慢路径分层、风险门控反思）+ WCAG 2.1 AA 无障碍标准。
- **团队分工**：
  - **CEO / 总控**：汇总三部门审计、按「用户影响 × 工程 ROI」排定 Sprint 1 需求单、把关文档/验证/发布。
  - **VP of Experience & QA（真实 Computer-Use）**：在 `https://greenagent.top` 实机跑完南京一日游选站闭环、家庭节能报告与障碍切换、全站资料/记忆/技能市场/390px 移动端审查。
  - **CTO / Agent 系统架构师**：只读分析 `data-prod/stream_runs.db` 近 30 轮遥测与生产日志，定位延迟、Token、反思税与后台争用根因。
  - **Head of Design & Frontend**：审查首屏视觉层级、表单无障碍、流式渲染性能、生产控制台噪声，并锁定全部 Playwright 契约边界。
- **基线版本**：`20261225-195111-1c4a3b`（`manifest_sha256=aafd8395c007410ec575a00cce514c6e90984676e3dfa9f17634a455db7af353`）
- **严格不改动范围**：Jev 模型/阈值与路由配置、检索排序权重与模型、`comparable_carbon.py` 碳排核算口径、论文文件、其他无关未提交工作区文件。

---

## 1. Sprint 1 需求单（P0 / P1 / P2）

### 🔴 P0 — 核心任务断点与性能瓶颈
1. **P0-1 家庭节能障碍切换误路由至通用出行微建议**（`src/agent/routing/router.py`）
   - **实机证据**：确认家庭节能方案（首项 `空调温度调高 1 度`）后，用户输入 `今天太热了，空调不想调高1度，换个更舒服的省电办法`，被误路由至日常小建议器，返回 `🏅 最适合你的低碳行动：短距离出行选择步行或骑行`，丢失节能方案上下文且违背用户诉求。
   - **方案**：在 `router.py` 的确定性规则链中新增家庭节能障碍/替换判定：当语句明确包含家庭节能/家电词（`空调|冰箱|洗衣机|热水器|电费|省电|节能|节水`）且包含障碍/替换表达（`不想|做不到|太热|太冷|不舒服|太麻烦|换个|换一个|替代|其他办法|别的办法`）时，确定性路由至 `domain='energy', act='plan', rule='energy_barrier_pivot'`，不再落入 `daily_action`。
2. **P0-2 纯回忆快路径前置 + 风险门控 Reflector**（`src/agent/core.py`、`src/agent/tool_dispatcher.py`）
   - **遥测证据**：`sr_1KR57szkD`（17 字纯回忆）即使跳过 RAG 仍耗时 **8.7s**，原因是 `_is_pure_recall` 位于 `core.py:2733`（在 Ontology/GlobalPlan/Reflexion 之后），且 `tool_dispatcher.py:460` 对单次只读工具成功查询（`household_profile`）仍无条件触发 2.6s 的 Reflector LLM 调用。
   - **方案**：
     - 在 `chat_react` 入口（`core.py:2455`）前置计算 `_is_pure_recall`，命中时跳过 RAG、LiveSearch、Ontology、GlobalPlan、Reflexion 召回，并将 `reflect=False` 传入 `run_react_loop`；
     - 在 `tool_dispatcher.py:460` 对 `reflect_and_revise()` 增加风险门控：当工具全部成功、仅调用 1 个只读查询工具（`household_profile`/`memory_search`/`carbon_query`/`user_profile`）且未命中 `max_steps` 时跳过 Reflector；凡涉及工具失败、多工具综合（`>=2`）、数值/规划工具或触达 `max_steps` 一律保留完整反思。

### 🟠 P1 — 高影响体验、可信度、延迟与无障碍修复
3. **P1-1 消除 `我的资料` 与 `我的记忆` 英文/原始字段泄漏**（`src/user_profile/user_profile.py`、`web/index.html`、`web/memory-continuity.js`）
   - `user_profile.py:93`：`energy_saving` 图标 `"[TIP]"` → `"💡"`；
   - `web/index.html`：`renderHouseholdProfileFields` 中文化字段名与枚举值（`peak_offpeak_usage` → `峰谷用电习惯`、`mixed` → `峰谷混用`、`beijing` → `北京`、`money` → `省钱优先`）；`getSuggestionStrategy` 中文化 `confirmed_interests`；
   - `web/memory-continuity.js:435`：`当前限制 · cycling` → `当前限制 · 骑行`（覆盖常见出行/节能目标中文映射）。
4. **P1-2 首屏去重立绘 + 表单无障碍 + 清理 `[DEBUG]` 日志 + 修复 60fps 冗余重绘 + 移动端输入防裁切**（`web/codex-ui.css`、`web/index.html`、`web/codex-stream.js`）
   - `web/codex-ui.css`：`body .welcome-pet { display: none; }` 消除首屏双宠物立绘冲突，同时保留 DOM 与 `#eco-companion` 全部 Playwright 契约；
   - `web/index.html`：为 14 处 `<label>` 补齐 `for="<id>"`，为 `#skill-scope`/`#skill-source-input` 补 `aria-label`，为 `#api-key-modal` 与 Auth 弹窗补 `role="dialog" aria-modal="true"`，收敛首屏 6 条 `[DEBUG]` 控制台日志至 `window.__GREEN_DEBUG__`，缩短输入框 placeholder（`想去哪儿，或想怎么省电？`）避免 390px 移动端折行裁切；
   - `web/codex-stream.js:292-299`：移除冗余 `else` 分支恢复 48ms Markdown 渲染节流，减少约 66% 流式 DOM 重绘开销。
5. **P1-3 家庭节能文案算术一致性 + 出行路线跳过无用 Wiki + 降频 60s 后台 Wiki 同步**（`src/agent/energy/planner.py`、`src/agent/core.py`、`src/scheduler.py`）
   - `energy/planner.py`：`ac_temp_up_1c` 根据用户 `ac_temp_setting`（如 `24°C`）动态计算目标温度（`24 + 1 = 25°C`），不再硬编码 `今天晚上(调到 26°C)`；
   - `core.py:1777`：点对点路线规划（`parse_travel_request(message).kind == 'route'`）跳过 `wiki.read`（原已记录 `个人 Wiki 不参与路线结论`，节省 160–770ms）；
   - `scheduler.py:344`：`sync_configured_wiki` 轮询间隔由 `60s` 调整为 `600s`（10 分钟），消除约 15% 持续后台 CPU/SQLite WAL 争用。

### 🟡 P2 — 报告一致性打磨
6. **P2-1 家庭节能 HTML 报告 4 维效用滑块最大余数法 100% 归一化**（`src/agent/templates/energy_plan_report.html`）
   - 替换独立 `Math.round`，确保 4 维权重展示之和恒为 `100%`（与旅行报告一致）。

---

## 2. 受管目标文件（11 个）

1. `src/agent/routing/router.py`
2. `src/agent/core.py`
3. `src/agent/tool_dispatcher.py`
4. `src/agent/energy/planner.py`
5. `src/scheduler.py`
6. `src/user_profile/user_profile.py`
7. `web/memory-continuity.js`
8. `web/index.html`
9. `web/codex-ui.css`
10. `web/codex-stream.js`
11. `src/agent/templates/energy_plan_report.html`

---

## 3. 验证与回退方案

- **单元测试**：新增 `tests/test_startup_sprint1_20261226.py`，覆盖能源障碍切换路由、纯回忆快路径前置、风险门控 Reflector、空调 24→25°C 算术一致性、Wiki 600s 调度间隔、资料/记忆中文化与无障碍标签。
- **隔离全量验证**：构建 manifest 绑定候选包，离线隔离运行完整 Python（primary_a/b + related + company）及核心 Playwright/Node UI 套件（含 `pet_companion_ui` / `beta_features_ui` / `codex_stream_ui` / `expert_energy_report` / `memory_continuity_ui` 等）。
- **受管发布与实机复测**：`scripts/publish_startup1226.py` 执行 `build` → `preflight` → `apply`（25 库热备）→ 常驻托管 → `verify`（20/20）→ 真实 Chrome Computer-Use 复测家庭节能障碍切换、纯回忆速度与洁净度、我的资料/记忆中文化、首屏单宠物与 0 console errors。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226.py rollback`（回退至 `20261225-195111-1c4a3b`）。
