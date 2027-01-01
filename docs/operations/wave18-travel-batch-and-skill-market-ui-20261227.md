# Wave 18 实施与真实 Computer-Use 闭环验收记录（2026-12-27）

- **任务对应设计文档**：`docs/design/wave18-travel-batch-and-skill-market-ui-20261227.md`
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并经真实 Chrome Computer-Use 6/6 全项 PASS**
- **当前线上 Release ID**：`20261227-045239-bfa5d3`
- **Manifest SHA-256**：`f0a6346321d54b366c75ea06cfb0121c668df27c4b023aa7351579714377e5bc`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`b8b6472409b724b645ebcc2ca31493e2291116d9fb0c95879d887a6d8e85811c`
- **前序回退基线**：`20261227-042626-f18bef`（Wave 17r3，26 个快照已备份）

## 1. 实际改动文件（共 4 个生产目标文件）

1. `src/server/routers/chat.py`
   - 在 `plan_action_kwargs()` 中放行并严格校验 `travel_place_batch`（`task_id`、`task_version`、`choices` 1–20 项，每项 `{day, place_index, poi_id}`），修复多日游 `⚡ 一键采纳推荐全部 N 站` 报 HTTP 400 的 P0 缺陷。
2. `web/index.html`
   - `window.ArtifactCanvas` 新增 `setTabVisible(isChatTab)`：切离对话页自动隐藏 `#ga-artifact-pane`，切回对话页无损恢复。
   - 新增 `window.launchSkillPack(promptText)` 一键切回对话并发送方案包示例。
   - 净化 `#skills-tab` 顶栏中文化（`绿色低碳能力中心`、`领域方案包`），新增 `开发者视图` 开关并默认隐藏 `自检`。
3. `web/skills.js`
   - 全量中文化分类与角色标签（`lifestyle → 绿色生活`、`profile → 用户画像`、`reasoning → 智能推理`、`critical → 核心必经`、`enrichment → 可选增强`）。
   - 默认隐藏内部开发技能（`skill-creator`、`Jev 需求判断`），点击 `开发者视图` 可一键展示。
   - 精简方案包首屏卡片高度确保 `▶ 立即试用` 与 `编排详情` 首屏可见；详情弹窗新增右上角 `✕`、底部 `▶ 立即在对话中试用` 主按钮与可点击交互的 SVG 编排节点探针（`#pack-node-inspector`），底层 KB/MCP/JSON 收拢进高级折叠区；合并并发重复的 `/api/skills` 请求。
4. `web/codex-ui.css`
   - 新增精简方案包卡片、主按钮、弹窗关闭钮、交互式 DAG 节点高亮与说明面板样式。

## 2. 验证结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）

- **隔离测试**：`test_wave18_travel_batch_and_skill_market_20261227.py` + Wave 16/17 单测 + 4 套 Playwright UI 回归（`staged_ux_studio_ui_20261218.cjs`、`codex_stream_ui_20261217.cjs`、`month_ui_20261219.cjs`、`travel_map_ui.cjs`）全部一次通过。
- **线上探针**：本地 `127.0.0.1:8001` 与公网 `https://greenagent.top` **20/20 PASS**（`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`）。
- **真实 Chrome Computer-Use 实机闭环复测（`1440×900`）**：
  - **Console Errors: `0` / Console Warnings: `0` / 4xx-5xx: `0`**（39/39 HTTP 200/202）
  - **6/6 项全过**：
    1. 多日游 `⚡ 一键采纳推荐全部 3 站`：`POST /api/runs` HTTP 202，一键推进至 `已定 4 / 5 站` — **PASS**
    2. 跨视图活画布隔离：切至 `技能市场` 自动隐藏右侧画布（100% 全宽），切回 `对话` 无损恢复 — **PASS**
    3. 分类胶囊全量中文化，零 `lifestyle`/`profile`/`reasoning` — **PASS**
    4. 默认隐藏 `skill-creator`/`Jev`/`自检`（`9 当前可用`），点 `开发者视图` 即显（`11 当前可用`）— **PASS**
    5. 首屏 3 张方案包卡片完整可见 `▶ 立即试用` 与 `编排详情`，`GET /api/skills` 去重为 1 次 — **PASS**
    6. 编排详情弹窗含右上角 `✕`、`▶ 立即在对话中试用`、交互式 SVG DAG + `#pack-node-inspector` 及折叠高级区 — **PASS**

## 3. 后续可选打磨（P2）

- 去除编排 SVG 外层 `role="img"` 以使内部 `<g role="button">` 节点在无障碍树中逐个暴露；
- 多日跨城游首程默认将直达高铁（G25，4.4h）排在需换乘普速（Z281，11.3h）前，并折叠自驾 25 条逐段桥名。
- 证据分级：本次验证属于 `OFFLINE_SIM` / `REAL_SERVICE_TECH`，未改动 Jev 配置、检索权重或论文正文。
