# Wave 17 设计方案：严寒骑行天气标志同步与低碳出行原生高德活画布（2026-12-27）

## 1. 背景与依据

承接 Wave 16 真实 Chrome Computer-Use 复测报告中留待收口的 2 项精细打磨点：

1. **严寒天气下 `weather.cycling_ok` 未同步写回导致的芯片与文字列表残留**：
   - `-3.9°C` 晴天场景下，`evaluate_cycling_weather()` 正确返回 `False`，前端卡片与严寒守卫徽章生效；但 `data['weather']['cycling_ok']` 仍为 `None`，导致 `route_handler.py` 底部快捷芯片仍生成 `今天不想骑行`，且 `_render_routes` 展开后的详细文字列表仍包含骑行方案。
2. **桌面端低碳出行活画布双卡重复与缺少交互地图**：
   - 此前 `ArtifactCanvas` 克隆 `.travel-card` 并移除 `.travel-map-placeholder`，导致右侧活画布无高德地图、左侧又必须保留原卡片（同屏出现两组「✓ 确认按此方案出发」按钮）。

## 2. 改动范围（共 3 个受管生产文件）

1. `src/agent/travel/route_handler.py`
   - 在生成路线建议、快捷芯片与 `_render_routes` 前，统一调用 `evaluate_cycling_weather(data['weather'])`：当判定不适宜骑行（`False`）时，写回 `data['weather']['cycling_ok'] = False` 与 `note`，使下游 `suggestions`、`_route_advice` 与前端完全一致。
   - 严寒/禁用骑行时，底部第 3 个快捷芯片替换为 `仅看地铁直达`（当主推已为公共交通时）或 `改按低排放优先`，绝不再出现 `今天不想骑行`；`_render_routes` 文字方案列表同步过滤掉被严寒守卫拦截的骑行项。
2. `web/index.html`
   - `window.ArtifactCanvas` 升级 `.travel-card` 承载模式为 **无损 DOM 迁移（Reparenting）+ 关闭自动归位**：
     - 活画布打开展示 `.travel-card` 时，将原 `.travel-card` 节点直接迁入 `#ga-ap-body`（原位置留轻量锚点），保留唯一 DOM `id`、`_toolResult`、`_updatePreview` 与高德地图实例，并触发地图 `resize()` / 渲染。
     - 关闭活画布、切换至新消息或重置时，自动将 `.travel-card` 无损归位至原消息 `.msg-slot-primary`，彻底消除重复按钮与重复 `id`。
3. `web/codex-ui.css`
   - 微调 `#ga-ap-body .travel-card` 在右侧活画布中的边距与地图容器高度适配，确保桌面 1440×900 下清晰舒展，移动端 `<1180px` 零侵入。

## 3. 验证与回退

- **自动化验证**：
  - 新增 `tests/test_wave17_travel_canvas_and_weather_chip_20261227.py`，覆盖低温 `-3.9°C` 同步写回 `cycling_ok=False`、`_render_routes` 过滤严寒骑行、快捷芯片消除 `今天不想骑行`，以及 `ArtifactCanvas` 原生无损迁移与归位契约。
  - 回归 Wave 13–16 单测 + 4 套 Playwright UI 套件（含 `travel_map_ui.cjs`）。
- **线上核验**：受管发布并核验本地与公网 20/20 探针（`restarts={server:0,tunnel:0}`）。
- **回退方案**：保留 Wave 16（`20261227-034951-8f5955`）完整镜像与 26 库热备。

## 4. Wave 17r2 热修增补（实机复测即时收口）

- 实机复测发现：
  1. `web/index.html` 中 `open()` 在 `renderSummary()` 迁入 `.travel-card` 后立即调用 `linkActiveMsg() → clearLinkedMsg() → restoreMovedCard()`，把刚迁入的卡片立刻迁回左栏导致右栏空白；热修改为仅在 `close()` 与 `renderSummary()` 起始调用 `restoreMovedCard()`，确保 `.travel-card` 与高德地图稳定驻留在 `#ga-ap-body`。
  2. `src/agent/travel/skills/catalog.py`（`TravelPreferenceRankerSkill`）在重排后覆写 `ctx.response.suggestions` 时未检查 `weather.cycling_ok is False` / `evaluate_cycling_weather`，热修补齐严寒禁骑芯片替换（`仅看地铁直达` / `改按低排放优先`）。
