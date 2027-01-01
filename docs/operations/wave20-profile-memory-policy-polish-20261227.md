# Wave 20 实施与真实 Computer-Use 闭环验收记录（2026-12-27）

- **任务对应设计文档**：`docs/design/wave20-profile-memory-policy-polish-20261227.md`
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并经真实 Chrome Computer-Use 4/4 全项 PASS**
- **当前线上 Release ID**：`20261227-052832-9b5854`
- **Manifest SHA-256**：`911f9ec71e6eb10dca3fb63120c325a84dd5641197b8314c68da09cb0bdb5ce2`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`51660f8f2fe4e479cead31ff63679e37f24e4471fc28fe4c6cabe9d3d2fbdd00`
- **前序回退基线**：`20261227-050818-3f7f9d`（Wave 19，26 个快照已备份）

## 1. 实际改动文件（共 5 个生产前端文件）

1. `web/beta-features.js`
   - 扩充 `valueLabels` 中文化映射（`water_conservation → 家庭节水`、`carbon_offset → 碳抵消与碳普惠`、`renewable_energy → 可再生能源` 等），并自动隐藏与「我的生活资料」重复的下方 12 字段「🏠 家庭节能画像」大卡。
   - 升级 `window.loadPolicies`：简洁日期时间格式（去除原始 ISO 微秒串）、清除全部卡片底部的 `同步于：...` 噪音行、新增实时关键词搜索框、12 条分页「加载更多动态」、3 行摘要截断及每张卡片的 **`▶ 问智能体解读`** 按钮。
2. `web/profile-graph.js`
   - 补齐全部画像图谱字段名、枚举值与不区分大小写的关系名中文化（彻底消除 `ac_temp_setting`、`HAS_HOUSEHOLD_FACT`、`beijing`、`money`、`uses_gas: false`、`commute_mode: mixed` 等）。
3. `web/memory-continuity.js`
   - 补齐 `_beliefLabel` 中文化（`ac_clean_filter → 清洗空调滤网`、`travel_mode_choice → 出行方式偏好` 等），并在 `时间线` 与 `关联` 标签页复用同项计数去重（`共 N 次`）。
4. `web/index.html` + `web/codex-ui.css`
   - 将 `#profile-tab` 顶部两枚长条按钮收拢为左上角紧凑水平操作栏 `.profile-top-actions`，新增动态搜索、摘要截断、解读按钮与分页样式。

## 2. 验证结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）

- **隔离测试**：`test_wave20_profile_memory_policy_20261227.py` + Wave 18/19 单测 + 4 套 Playwright UI 回归全绿。
- **线上探针**：本地 `127.0.0.1:8001` 与公网 `https://greenagent.top` **20/20 PASS**（`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`）。
- **真实 Chrome Computer-Use 零 LLM 成本复测（`1440×900`）**：
  - **Console Errors: `0` / Console Warnings: `0` / 4xx-5xx: `0`**（28/28 HTTP 200）
  - **4/4 全过**：
    1. 「我的资料」：顶部水平按钮栏释放首屏、重复家庭节能画像已消除、推测兴趣与画像图谱 100% 中文化（零英文泄露）— **PASS**
    2. 「记忆中心」：`当前限制 · 清洗空调滤网 / 出行方式偏好` 中文化，`时间线` 与 `关联` 均已合并同项计数去重 — **PASS**
    3. 「绿色低碳动态」：时间格式清爽、无 `同步于：` 噪音行，搜索 `特高压` 实时过滤为 4 条、默认 12 条 + `加载更多动态（还剩 38 条）`、3 行截断与 `▶ 问智能体解读` 全部到位 — **PASS**
    4. 健康度全 0 — **PASS**

## 3. 限制与证据分级

- 证据分级：本次验证属于 `OFFLINE_SIM` / `REAL_SERVICE_TECH`，未改动 Jev 配置、检索权重或论文正文。
- 轻微留待项：画像图谱后端返回中含不同 `node_type` 的同名家庭节点导致列表仍有 2 份（前端已 100% 中文化），可在后续按显示标题去重。
