# Wave 19 实施与真实 Computer-Use 闭环验收记录（2026-12-27）

- **任务对应设计文档**：`docs/design/wave19-cross-city-and-a11y-polish-20261227.md`
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并经真实 Chrome Computer-Use 3/3 全项 PASS**
- **当前线上 Release ID**：`20261227-050818-3f7f9d`
- **Manifest SHA-256**：`fa7a1b0fee3b502dc8b900193f0e58bb846ccdfdf18cf2919ac0c8effabf282d`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`52e2277a833e81bef408f8338413367a1440d1b7b4a04a3e99c6a91c0fda4253`
- **前序回退基线**：`20261227-045239-bfa5d3`（Wave 18，26 个快照已备份）

## 1. 实际改动文件（共 3 个生产目标文件）

1. `web/travel-map.js`
   - `showArrival()`：首程单条方案步骤 `> 4` 条时自动折叠为 `<details class="itinerary-arrival-steps">展开逐段走法（共 N 步）</details>`，消除跨城自驾 24 条高速桥名文字墙；低碳推荐单程 `≥ 6 小时` 且存在 `≤ 5 小时` 快捷铁路方案时，在首程顶部前置 `⏱️ 跨城时效提示`。
   - `renderDay()`：跨城慢车时效提示由 `days.length === 1` 扩展至 `days.length <= 2`（动态适配 1–2 日短途跨城行程），保持 `comparable_carbon.py` 低碳排序不变量不变。
2. `web/skills.js`
   - 将 `<svg class="pack-dag-svg">` 由 `role="img"` 改为 `role="group"`，使内部 7 个 `<g role="button" tabindex="0">` 编排节点在无障碍树中逐个暴露并支持键盘/点击切换 `#pack-node-inspector`。
3. `web/index.html`
   - 拼接 `本轮暂未取得完整结果` 文案时清洗 `error.message` 末尾已有句号，消除双句号 `。。`。

## 2. 验证结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）

- **隔离测试**：`test_wave19_cross_city_and_a11y_20261227.py` + Wave 17/18 单测 + 4 套 Playwright UI 回归全绿。
- **线上探针**：本地 `127.0.0.1:8001` 与公网 `https://greenagent.top` **20/20 PASS**（`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`）。
- **真实 Chrome Computer-Use 零 LLM 成本复测（`1440×900`）**：
  - **Console Errors: `0` / Console Warnings: `0` / 4xx-5xx: `0`**（19/19 HTTP 200）
  - **3/3 全过**：
    1. 南京 2 日游首程前置显示 `⏱️ 跨城时效提示：低碳推荐单程约 11.3 小时，短途行程建议优先对比「公共交通（含铁路） · 263 分钟」。`，自驾 24 条高速路名折叠为 `展开逐段走法（共 24 步）` — **PASS**
    2. `绿色低碳出行全能包` 编排弹窗 7 个 SVG 节点逐个暴露为可点击 `button`，点击第 2 个节点 `2.路线与天气取证` 后 `#pack-node-inspector` 实时更新 — **PASS**
    3. 全程 0 报错 / 0 警告 / 0 失败请求 — **PASS**

## 3. 限制与证据分级

- 本次验证属于工程功能与线上实机体验验证（`OFFLINE_SIM` / `REAL_SERVICE_TECH`），未改动 Jev 配置、检索排序权重、`comparable_carbon.py` 排序或论文正文。
