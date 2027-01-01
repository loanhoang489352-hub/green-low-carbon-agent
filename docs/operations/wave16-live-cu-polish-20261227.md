# Wave 16 实施与真实 Computer-Use 闭环验收记录（2026-12-27）

- **任务对应设计文档**：`docs/design/wave16-live-cu-polish-20261227.md`
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并经真实 Chrome Computer-Use 闭环复测**
- **线上 Release ID**：`20261227-034951-8f5955`
- **Manifest SHA-256**：`9cbb493afdb6cd36b60f7bb10eaddaf3e36d01fa3e888c7663af526b45b93d41`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`497cd6b220d01b7736911c96ba0dce2e6b38447b70b735fd750ae2386249e894`
- **前序回退基线**：`20261227-033340-7068e5`（Wave 15，26 个快照已备份）

## 1. 实际改动文件（共 4 个生产目标文件）

1. `src/agent/travel/route_handler.py`
   - 新增单轮显式低碳/省钱/省时意图识别（`最环保|最低碳|最省碳|碳排最低|最绿色|低碳优先|减碳优先|环保优先` 等，排除否定表达），严格遵循 **`single_turn > standing`** 临时覆写 `work.arguments['weights']`，不污染长期保存权重。
   - 在 `suggestions` 与 `_route_advice` 中纳入 `weather.cycling_ok is False` 判断。
2. `src/agent/core.py`
   - 在 `chat_react` 中将已召回的 `rags` 与 `ontology['hits']` 组装为中文证据分级 `react_knowledge_refs` 并透传至 `EnhancedAgentResponse(..., knowledge_refs=react_knowledge_refs[:6])`。
   - 新增 `_is_pure_fact_query` 门控，在纯政策/电价/标准类问答中抑制无关 `behavior_scaffold` 与 `execution_plan`。
3. `web/index.html`
   - `window.ArtifactCanvas` 维护当前激活消息 `_activeMsgEl`，桌面活画布展开时给左侧消息打标 `.is-in-artifact-pane` 并挂载 `.ga-canvas-linked-pill`（`📌 ...已在右侧活画布打开 · 点击聚焦`），关闭时自动恢复。
   - 移除 `#ga-ap-iframe` 上冗余的 `sandbox="allow-scripts allow-same-origin ..."` 属性，同时保持 `^/api/reports/` 同源白名单门禁。
4. `web/codex-ui.css`
   - 在 `@media (min-width: 1180px)` 下自动隐藏 `.message.is-in-artifact-pane` 左侧重复的 `.energy-card` / `.itinerary-card`，仅展示 `.ga-canvas-linked-pill`。

## 2. 验证命令与实测结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）

- **隔离测试**：
  - `wave16_unit`（`test_wave16_live_cu_polish_20261227.py` + Wave 13–15 单测 + `test_travel_energy_staged_lifecycle_20261218.py`）：PASS（3.99s）
  - 4 套 Playwright UI 回归（`staged_ux_studio_ui_20261218.cjs`、`codex_stream_ui_20261217.cjs`、`month_ui_20261219.cjs`、`travel_map_ui.cjs`）：4/4 PASS
- **线上探针**：本地 `127.0.0.1:8001` 与公网 `https://greenagent.top` **20/20 PASS**（`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`）。
- **真实 Chrome Computer-Use 实机复测（`1440×900`，已登录账号，全程 101 条请求）**：
  - **Console Errors: `0` / Console Warnings: `0` / 4xx-5xx: `0`**
  - **5/6 项完全通过**：
    1. 家庭节能 Split-Pane 双卡去重（左侧收起为单行聚焦胶囊，同屏仅 1 组确认按钮）— **PASS**
    2. 右侧「完整 HTML 报告」标签页 0 `iframe sandbox` 告警 — **PASS**
    3. `从北京西站到天安门怎么去最环保` 推荐变为 `公交+地铁 · 方案3`（`0.092 kg`），不再被历史舒适权重反超为自驾 — **PASS**
    4. `北京居民阶梯电价标准是什么？` 成功渲染 `[1] 现行有效`、`[2] 现行有效`、`[3]–[6] 待核实` 引文胶囊，悬停 `[1]` 弹出证据 Popover — **PASS**
    5. 纯事实电价问答不再误挂「晚上关电视插排」行动执行意图卡，响应降至 19s 并显示 `🌱 绿色省算` — **PASS**
  - **1 项残留细节（待下轮收口）**：
    6. 严寒天气下 `出行提示` 已净化，但底部快捷芯片仍显示 `今天不想骑行`（因低温时 `evaluate_cycling_weather` 未将 `data['weather']['cycling_ok']` 设为 `False`，前端是以 `temp_c <= 5` 触发严寒守卫）；另低碳出行活画布左侧保留交互地图时两侧同屏仍有两组「确认按此方案出发」按钮。

## 3. 限制与下一步

- **证据分级**：本次验证为工程功能与线上实机体验验证（`OFFLINE_SIM` / `REAL_SERVICE_TECH`），不代表自然人对照实验（`NATURAL_USER_HCI`）或实测减排收益（`MEASURED_CARBON`）。
- **下一步可选优化**：同步 `evaluate_cycling_weather` → `weather.cycling_ok = False` 彻底消除低温下的 `今天不想骑行` 芯片与文字列表骑行残留，并将高德交互地图原生移入右侧低碳出行活画布以实现出行双卡去重。
