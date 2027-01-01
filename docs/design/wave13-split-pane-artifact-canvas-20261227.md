# Wave 13 设计方案：桌面端 Split-Pane 活方案画布（借鉴 Claude Artifacts / Codex，2026-12-27）

## 1. 目标与方法论依据

依据 [agent-ux-methodology-survey-20261227.md](file:///d:/green-agent/docs/research/agent-ux-methodology-survey-20261227.md) #1（Claude Artifacts / OpenAI Codex Split-Pane 模式）：
- 将桌面宽屏（`≥ 1180px`）工作区升级为「**左栏对话流 + 右栏固定活画布（`#ga-artifact-pane`）**」。
- 当助手产出家庭节能方案、低碳出行路线/行程或 `/api/reports/...html` 完整报告时，右栏自动展开并**原地更新**最新交付物，提供 **`交互画布`** 与 **`完整 HTML 报告`（同源 `<iframe>` 原位预览，免跳新标签页）** 双模式切换，以及随时可收起/重开的开关按钮。
- 严格保留聊天流内原有 DOM 节点与选择器（100% 兼容所有既有 Playwright UI 契约），且 `< 1180px` 移动端完全隐藏右栏、零视口挤压。

## 2. 改动范围（2 个前端文件）

1. **`web/index.html`**：
   - 在 `#chat-tab` 内新增 `#ga-artifact-pane` 侧边活画布容器与轻量 JS 控制器 `window.ArtifactCanvas`（`open(payload)` / `close()` / `reset()`）。
   - 在 `mountAssistantExtras` 交付富卡片或报告链接时自动同步刷新右栏活画布；在新对话/切换会话时自动清空隐藏。
2. **`web/codex-ui.css`**：
   - 新增 `@media (min-width: 1180px)` 下 `#chat-tab.has-artifact-pane` 的 Flex/Grid 双栏布局样式（左栏自适应对话流、右栏 `44% / max-width: 560px` 独立滚动活画布、标签切换与平滑过渡），移动端保持原单栏布局。

## 3. 验证与回退

- 隔离验证：`tests/test_wave13_split_pane_20261227.py` + `tests/staged_ux_studio_ui_20261218.cjs` + `tests/codex_stream_ui_20261217.cjs` + `tests/month_ui_20261219.cjs` + `tests/travel_map_ui.cjs`。
- 受管发布：`scripts/publish_wave13_1227.py`（基线 `20261227-024849-285702`，支持一键 `rollback`）。
