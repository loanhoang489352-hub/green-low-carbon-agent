# Wave 20 设计方案：我的资料、记忆中心与绿色低碳动态全面中文化与产品化升级（2026-12-27）

## 1. 背景与实测依据

基于 `https://greenagent.top`（`20261227-050818-3f7f9d`）真实 Chrome Computer-Use 对「我的资料 / 记忆中心 / 绿色低碳动态」三大页面的全面审计结果：

1. **「我的资料」**：顶部两个按钮被拉成 1100px 宽的竖向白条占去首屏 ~120px；家庭能源 12 项字段在「我的生活资料」与下方「🏠 家庭节能画像」重复渲染 2 遍；「画像图谱」节点列表重复渲染 2 份且大面积泄露原始英文键名与大写关系名（`ac_temp_setting`、`HAS_HOUSEHOLD_FACT`、`beijing`、`money`、`uses_gas: false`、`water_conservation`、`carbon_offset`、`commute_mode: mixed` 等）。
2. **「记忆中心」**：`偏好与事实` 底部 `当前限制` 泄露 `ac_clean_filter` / `travel_mode_choice`；`关联` 与 `时间线` 标签页未复用同项计数去重。
3. **「绿色低碳动态」**：顶部与全部 50 张卡片充斥原始 ISO 微秒时间戳（`2026-12-27T02:00:21.330013`）及重复的 `同步于：...` 工程提示；一次性渲染 50 条长正文且无关键词搜索、无分页、缺少与对话页联动的 `▶ 问智能体解读` 入口。

## 2. 改动范围（共 5 个受管生产前端文件）

1. `web/beta-features.js`
   - 补齐 `valueLabels` 中文化映射（`water_conservation`、`carbon_offset`、`renewable_energy`、`beijing`、`money`、`mixed` 等）。
   - 渲染「我的生活资料」后自动收敛下方重复的「🏠 家庭节能画像」卡片，消除 12 字段双份重复。
   - 升级 `window.loadPolicies`：将 ISO 微秒时间格式化为简洁 `YYYY-MM-DD HH:MM`、移除每张卡片底部的 `同步于：...` 噪音行、新增关键词搜索框 + 12 条分页「加载更多」+ 3 行摘要截断 + 每张卡片的 **`▶ 问智能体解读`** 一键对话按钮。
2. `web/profile-graph.js`
   - 补齐全部家庭/画像字段、枚举值与不区分大小写的关系名中文化（消除 `HAS_HOUSEHOLD_FACT`、`ac_temp_setting`、`beijing`、`money`、`uses_gas: false`、`commute_mode: mixed` 等）。
   - 对语义重复的 `(node_type, field, value)` 节点去重，消除图谱底部 12 项节点双份重复。
3. `web/memory-continuity.js`
   - 补齐 `_beliefLabel` 中文化映射（`ac_clean_filter → 清洗空调滤网`、`travel_mode_choice → 出行方式偏好` 等）。
   - 将同项计数去重（`（共 N 次）`）复用到 `时间线`（按日+内容）与 `关联`（按域+内容）标签页。
4. `web/index.html`
   - 将 `#profile-tab` 顶部 `完善个性化设置` 与 `行为画像与行动反馈` 收纳为紧凑水平操作栏 `.profile-top-actions`。
5. `web/codex-ui.css`
   - 新增 `.profile-top-actions`、`.policy-toolbar`、`.policy-search`、`.policy-summary-clamp`、`.policy-card-actions`、`.policy-ask-btn`、`.policy-load-more` 样式。

## 3. 验证与回退

- **自动化验证**：新增 `tests/test_wave20_profile_memory_policy_20261227.py` + Wave 18/19 单测 + 4 套 Playwright UI 回归。
- **线上核验**：受管发布并核验 20/20 本地与公网探针，随后以零 LLM 成本 Chrome Computer-Use 复测三大页面确认全部 P1 修复生效且 0 报错 / 0 警告。
- **回退方案**：保留 Wave 19（`20261227-050818-3f7f9d`）完整镜像与 26 库热备。
