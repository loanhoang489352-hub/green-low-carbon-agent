# Wave 19 设计方案：跨城首程可读性、1–2 日高铁时效提示与编排 DAG 无障碍收口（2026-12-27）

## 1. 背景与依据

承接 Wave 18 真实 Chrome Computer-Use 压测留痕的 4 项 P2 精细体验打磨点（保持 `comparable_carbon.py` 低碳排序不变量不变）：

1. **跨城首程自驾 25 条逐段桥名文字墙**：`web/travel-map.js` 的 `showArrival()` 将最多 24 条原始步骤直接平铺，导致展开首程后画面被长段高速桥名淹没。
2. **2 日跨城短途慢车时效提示缺失**：原 `renderDay()` 仅在 `days.length === 1` 时提示慢车耗时，2 日游（如北京→南京 Z281 11.3h vs G25 4.4h）未在首程前置提示。
3. **技能市场编排 DAG 无障碍节点暴露**：`web/skills.js` 的 `<svg class="pack-dag-svg" role="img">` 将内部可点击 `<g role="button">` 节点折叠为单一图像，影响键盘与辅助技术逐节点访问。
4. **错误提示双句号 `。。`**：`web/index.html` 在拼接 `error.message` 与 `。可先查看本轮结果或历史记录。` 时未去除末尾已有句号。

## 2. 改动范围（共 3 个受管生产文件）

1. `web/travel-map.js`
   - `showArrival()`：当某条首程方案步骤 `> 4` 条时，自动折叠进 `<details class="itinerary-arrival-steps"><summary>展开逐段走法（N 步）</summary>...</details>`；当存在单程 `≥ 6 小时` 的低碳推荐且有 `≤ 5 小时` 的快捷铁路方案时，在首程顶部前置醒目高铁时效提示。
   - `renderDay()`：将跨城时效提示由 `days.length === 1` 扩展至 `days.length <= 2`（动态显示 `{days.length} 日跨城提示`）。
2. `web/skills.js`
   - 将 `<svg class="pack-dag-svg" ... role="img">` 改为 `role="group"`，使每个 `<g class="pack-dag-node" role="button" tabindex="0">` 在无障碍树中独立可聚焦、可点击。
3. `web/index.html`
   - 拼接 `本轮暂未取得完整结果` 错误文案前清洗 `error.message` 末尾重复句号，消除 `。。`。

## 3. 验证与回退

- **自动化验证**：新增 `tests/test_wave19_cross_city_and_a11y_20261227.py` + Wave 18 单测 + 4 套 Playwright UI 套件（含 `travel_map_ui.cjs`）。
- **线上核验**：受管发布并核验 20/20 本地与公网探针（`restarts={server:0,tunnel:0}`）。
- **回退方案**：保留 Wave 18（`20261227-045239-bfa5d3`）完整镜像与 26 库热备。
