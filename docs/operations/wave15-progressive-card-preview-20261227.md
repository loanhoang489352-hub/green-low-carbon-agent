# Wave 15 实施与线上验证记录：渐进式 `card_preview` 提前出卡与乐观打卡反馈（2026-12-27）

- **任务对应设计文档**：`docs/design/wave15-progressive-card-preview-20261227.md`
- **调研来源**：`docs/research/agent-ux-methodology-survey-20261227.md`（Top 6 借鉴项之 #2 Google A2UI / Vercel AI SDK 受控组件流与乐观更新；至此 6 项方法论升级全部落地）
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并线上验证通过**
- **线上 Release ID**：`20261227-033340-7068e5`
- **Manifest SHA-256**：`dbceea92e117c2ae25449005fd527743dc80b28b749bebdace4949269dccf592`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`db0ba576bb25199084825cc434a00659c4e627a52a4b113f73dc06b0c6f4aab7`
- **前序回退基线**：`20261227-032412-472a3e`（Wave 14，25 个快照已备份）

## 1. 实际改动文件（共 4 个生产目标文件）

1. `src/agent/energy/handler.py`
   - 在 `EnergyPlanner.generate_plan()` 结束后的 `work.trace.finish(work.energy_step, ...)` 中附带结构化 `card_preview` 载荷（Top-3 已通过守卫的节能行动标题、难度、执行时机、`focus`、`plan_stage` 与受 `estimate_kind` / `quantified_fields` 严格门控的估算摘要），通过现有 `EVENT_STATUS` 实时推流至前端（零新增 API、零额外 LLM token）。
2. `web/index.html`
   - 在 `window.FrontierUX` 新增纯 DOM 安全渲染函数 `renderCardPreview(bubble, preview)`，并在 `appendLiveTrace(entry)` 收到 `entry.detail.card_preview` 时将 `.ga-stream-skeleton` 原地水合为 `.ga-card-preview` 渐进预览卡；待终态回答到达后无缝替换为完整方案卡。
3. `web/codex-ui.css`
   - 新增 `.ga-card-preview` 渐进预览卡样式及 `.thx-btn.is-optimistic` 乐观打卡高亮反馈样式。
4. `web/theory-showcase.js`
   - 将登录态 `/api/behavior/quick-checkin` 升级为 `<16ms` 乐观 Beta-Bernoulli 更新（`✓ 已记录（正在云端同步…）`）+ 服务端权威响应对账 + 异常精确快照回滚（`提交未完成，已恢复原状态，请稍后重试。`）。

## 2. 验证命令与结果

- **测试命令**：
  - `python d:\green-agent\scripts\publish_wave15_1227.py build`
  - `python d:\green-agent\.dev-run\wave15_1227\check.py`
  - `python d:\green-agent\scripts\publish_wave15_1227.py preflight`
  - `python d:\green-agent\scripts\publish_wave15_1227.py apply`
  - `python d:\green-agent\scripts\publish_wave15_1227.py verify`
- **测试结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）**：
  - `wave15_unit`（`test_wave15_progressive_preview_20261227.py`、`test_wave14_frontier_ux_20261227.py`、`test_wave13_split_pane_20261227.py`、`test_energy_handler_loop12.py`、`test_travel_energy_staged_lifecycle_20261218.py`）：PASS（18.74s）
  - `staged_ux_studio_ui_20261218.cjs`：PASS（7.79s）
  - `codex_stream_ui_20261217.cjs`：PASS（6.91s）
  - `month_ui_20261219.cjs`：PASS（3.29s）
  - `travel_map_ui.cjs`：PASS（9.65s）
  - 本地与公网 20 项探针（`http://127.0.0.1:8001` 与 `https://greenagent.top`）：**20/20 PASS**，`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`，`status: "running"`。

## 3. 限制与后续建议

- **证据分级**：本次验证属于工程功能、流式契约与线上可用性验证（`OFFLINE_SIM` / `REAL_SERVICE_TECH`）；自然人感知延迟收益（`NATURAL_USER_HCI`）与真实行为减排（`MEASURED_CARBON`）需后续真实用户对照实验测量。
- **方法论路线图状态**：`docs/research/agent-ux-methodology-survey-20261227.md` 提炼的 6 项前沿 Agent UX 升级已按 Wave 13 → Wave 14 → Wave 15 全部受管上线并留痕。
