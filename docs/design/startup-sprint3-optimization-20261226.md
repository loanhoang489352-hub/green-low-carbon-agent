# AI 初创公司模式 Sprint 3：卡片首屏时效提示、错误恢复去重与 WCAG 2.1 AA 交互收口方案（2026-12-26）

- **基线版本**：`20261226-090703-eb2c00`（`manifest_sha256=a940e784521e6b0601775a157019e7c6c441798751a166715bf5f60bb9a9f71c`）
- **状态**：已设计（待实施、隔离验证、受管发布与实机复测）
- **严格不改动范围**：Jev 模型/阈值、检索排序权重/模型、`comparable_carbon.py` 排序不变量、论文文件与其他未提交工作区文件。

---

## 1. Sprint 3 目标与证据（5 个受管目标文件）

1. **S3-1 折叠态 `单程到达` 卡片头部前置 1 日跨城时效提示**（`web/travel-map.js`）
   - **Sprint 2 实机证据**：在 `明天从北京南站去南京一日游` 对话卡片中，`单程到达` 头部将 679 分钟普快标为 `推荐`，而 1 日游时效提示藏在 `展开完整回答` 折叠区内部。
   - **方案**：保留 `comparable_carbon.py` 碳排排序不变量；在 `drawDay()` 渲染 `leg.role === 'arrival'` 且 `days.length === 1`、当前推荐时长 `>= 360 分钟` 且存在 `<= 300 分钟` 更快方案时，在 `单程到达` 标题下方直接呈现 1 行醒目提示条（`⏱️ 1 日跨城提示：低碳推荐单程约 X.X 小时，当日往返建议切换对比「... · N分钟」。`）。
2. **S3-2 消除错误态双重恢复按钮冲突**（`web/index.html`）
   - **Design 审计证据**：当 `turnCommand && chatPostAttempted` 失败时，同时渲染气泡内 `.retry-btn`（`查看本轮结果`）与底部 `#command-recovery-button`（`查看上一轮结果`），两个按钮调用同一恢复逻辑但文案互相矛盾。
   - **方案**：保留 `#command-recovery-status` / `#command-recovery-button` 全部 Playwright 契约不动，仅当 `turnCommand && chatPostAttempted` 为真时抑制气泡内重复 `.retry-btn`。
3. **S3-3 导航按钮与 Studio 标签页 WCAG 2.1 AA 键盘无障碍**（`web/index.html`、`web/theory-showcase.js`、`web/company-panel.css`）
   - `web/index.html:5377`：`.travel-nav-btn` 增加 `role="button" tabindex="0"` 与 Enter/Space 键盘触发；
   - `web/theory-showcase.js:420-450`：`.ga-dock-pill` 按钮补齐 `aria-pressed` 并随 `setOpenState()` 同步更新；
   - `web/company-panel.css`：为 `.company-panel button` 增加 `:focus-visible` 焦点环，并在 `<=480px` 移动端将 `.company-close` 触控热区提升至 `36×36px`。
4. **S3-4 旅行 HTML 报告按钮 `:hover` 与选中态视觉区分**（`src/agent/templates/travel_plan_report.html`）
   - **Design 审计证据**：第 38 行 `button:hover` 与 `button[aria-pressed=true]` 共用同色深绿实心填充，导致鼠标悬停未选中障碍芯片时与已选中状态无法区分。
   - **方案**：悬停未选中按钮使用浅绿底色（`background: var(--soft); color: var(--green)`），已选中/主按钮保持深绿实心填充。

---

## 2. 验证与回退

- **单元测试**：新增 `tests/test_startup_sprint3_20261226.py` 覆盖全部 4 项改动。
- **隔离全量验证**：`python d:\green-agent\.dev-run\startup1226s3\check.py`（包含 `command_recovery_ui_loop9.cjs`、`travel_map_ui.cjs`、`itinerary_map_ui_20261029.cjs`、`staged_ux_studio_ui_20261218.cjs`、`company_panel_ui.cjs` 等全部相关 UI 契约套件）。
- **受管发布与复测**：`scripts/publish_startup1226_s3.py` 执行 `build` → `preflight` → `apply`（25 库热备）→ 常驻托管 → `verify`（20/20）→ 真实 Chrome Computer-Use 复测。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226_s3.py rollback`（回退至 `20261226-090703-eb2c00`）。
