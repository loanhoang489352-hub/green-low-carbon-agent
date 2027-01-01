# Wave 17（含 17r2 / 17r3）实施与真实 Computer-Use 闭环验收记录（2026-12-27）

- **任务对应设计文档**：`docs/design/wave17-travel-canvas-and-weather-chip-20261227.md`
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并经真实 Chrome Computer-Use 全项 4/4 PASS**
- **当前线上 Release ID**：`20261227-042626-f18bef`（经 `17` `20261227-041034-140deb` → `17r2` `20261227-041910-6a940a` → `17r3` `20261227-042626-f18bef` 闭环收口）
- **Manifest SHA-256**：`fb9d16e11b7ba654019185f96eec8233d46a9a8d512f28851196be4a7ee7794d`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`f78b8768b5873d3a0fd1cca6a2fa2fdf3e24df4b77a82b338c42ccf16924b53e`
- **前序回退基线**：`20261227-034951-8f5955`（Wave 16，26 个快照已备份）

## 1. 实际改动文件（累计 4 个生产目标文件）

1. `src/agent/travel/route_handler.py`
   - 在 `finalize()` 中统一调用 `evaluate_cycling_weather(data['weather'])`，严寒/极端天气时同步写回 `data['weather']['cycling_ok'] = False` 与 `note`。
   - 严寒/禁用骑行时，底部快捷芯片替换为 `仅看地铁直达`（主推已为公共交通时）或 `改按低排放优先`；`_render_routes` 详细文字列表同步过滤掉被严寒守卫拦截的骑行项。
2. `src/agent/travel/skills/catalog.py`（Wave 17r2）
   - `TravelPreferenceRankerSkill` 在重排后覆写 `ctx.response.suggestions` 时同步校验 `weather.cycling_ok` / `evaluate_cycling_weather`，彻底消除低温下的 `今天不想骑行` 按钮。
3. `web/index.html`（Wave 17 / 17r2 / 17r3）
   - `window.ArtifactCanvas` 将 `.travel-card` 升级为 **无损 DOM 迁移（Reparenting）+ 关闭自动归位**：保留唯一 DOM `id`、`_toolResult`、高德地图实例，并触发 `_amapMap.resize()`；仅在 `close()` 与 `renderSummary()` 起始调用 `restoreMovedCard()`。
   - `setupChatContainerDelegation()` 同时在 `#chat-container` 与 `#ga-ap-body` 绑定同一套点击/键盘事件委托（`handleDelegatedClick` / `handleDelegatedKeydown`），使迁入右侧活画布的路线卡片、地图联动、确认按钮与高德导航交互 100% 等效。
4. `web/codex-ui.css`
   - 适配 `#ga-ap-body .travel-card` 边距与 `.travel-map-placeholder` 高度（`min-height: 240px`）。

## 2. 验证结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）

- **隔离测试**：`test_wave17_travel_canvas_and_weather_chip_20261227.py` + Wave 13–16 单测 + Playwright `staged_ux_studio_ui_20261218.cjs` / `codex_stream_ui_20261217.cjs` / `month_ui_20261219.cjs` / `travel_map_ui.cjs` 全绿。
- **线上探针**：本地 `127.0.0.1:8001` 与公网 `https://greenagent.top` **20/20 PASS**（`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`）。
- **真实 Chrome Computer-Use 实机闭环复测（`1440×900`）**：
  - **快捷芯片净化**：**PASS**（`就选推荐的公交+地铁出发` / `改按省时优先` / `仅看地铁直达`，零 `今天不想骑行`）。
  - **文字列表净化**：**PASS**（严寒展开详细解读已无骑行项）。
  - **原生高德活画布 + 路线切换 + 关闭归位**：**PASS**（右侧自动展示原生高德交互地图与路线卡，左侧仅留聚焦胶囊；在右侧画布内点击 `查看 自驾 方案` 立即切换地图高亮、`同城路线报告` 与 `高德导航 · 自驾`；点击 `✕` 无损归位至左侧对话流）。
  - **健康度**：**PASS**（Console Errors `0` / Console Warnings `0` / 4xx-5xx `0`）。

## 3. 限制与证据分级

- 本次验证为工程功能与线上实机体验验证（`OFFLINE_SIM` / `REAL_SERVICE_TECH`），不替代自然人对照实验（`NATURAL_USER_HCI`）或实测减排收益（`MEASURED_CARBON`）。未改动 Jev 配置、检索权重或论文正文。
