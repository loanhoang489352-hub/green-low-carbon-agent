# Wave 13 实施与发布记录：桌面端 Split-Pane 活方案画布（2026-12-27）

- **设计依据**：`docs/design/wave13-split-pane-artifact-canvas-20261227.md`（对标 Claude Artifacts / Codex）
- **发布版本**：`20261227-031753-3cbe5a`（基线 `20261227-024849-285702`）
- **Manifest SHA256**：`e979655ae7cd53718fefd8bfde72029faa781e6f01a5901182d487a9ef2e4be6`（686 files，2 targets，684 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（2 个受控发布目标文件）

1. **`web/index.html`**：新增右侧固定活画布 `#ga-artifact-pane`、顶栏切换按钮 `#artifact-toggle-btn`（`◫ 画布`）及 `window.ArtifactCanvas` 控制器；在 `mountAssistantExtras` 产出家庭节能/低碳出行卡片或 `/api/reports/...html` 报告链接时原地更新右侧画布，支持「方案卡片」与「完整 HTML 报告（同源 `<iframe>` 原位预览）」双标签切换；宽屏（`≥1360px`）自动展开，`1180–1359px` 可一键展开，新对话自动收起重置。
2. **`web/codex-ui.css`**：新增 `@media (min-width: 1180px)` 下 `.main-content.has-artifact-pane` 双栏布局（左栏 `62%` 对话流、右栏 `38% / 340–480px` 活画布），移动端完全零侵入。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- Python 回归：`wave13_unit` 全绿；Playwright UI 契约：4/4 全绿（`staged_ux_studio_ui_20261218`、`codex_stream_ui_20261217`、`month_ui_20261219`、`travel_map_ui`）。
