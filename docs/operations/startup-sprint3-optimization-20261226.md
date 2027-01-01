# AI 初创公司模式 Sprint 3：实施与线上闭环复测记录（2026-12-26）

- **对应设计文档**：`docs/design/startup-sprint3-optimization-20261226.md`
- **基线版本**：`20261226-090703-eb2c00`（`manifest_sha256=a940e784521e6b0601775a157019e7c6c441798751a166715bf5f60bb9a9f71c`）
- **上线版本**：`20261226-093818-682c04`（`manifest_sha256=ca4d69cef7f993eb2388dd7e2be2aed204a0bdea9aab7d614383b17adbe0c136`，5 个受管目标文件，681 个未变）
- **状态区分**：
  - **已设计**：`docs/design/startup-sprint3-optimization-20261226.md`
  - **已实现**：5 个受管目标文件 + 回归测试 `tests/test_startup_sprint3_20261226.py`
  - **已验证**：6 组 Python 回归（22/22）+ 11 组现行 Playwright/Node UI 契约套件全绿 + 20/20 本地/公网核验 + 真实 Chrome Computer-Use 线上 3/3 闭环复测
  - **已部署**：`https://greenagent.top`（本地 `127.0.0.1:8001` + Cloudflare 命名隧道常驻托管，`restarts={server: 0, tunnel: 0}`，`data-prod` 保留 25 库热备）

---

## 1. 实际改动清单（5 个受管文件）

1. **`web/travel-map.js`（S3-1）**：在 `drawDay()` 渲染 `leg.role === 'arrival'` 且 `days.length === 1`、低碳推荐单程 `>= 360 分钟` 且存在 `<= 300 分钟` 快捷班次时，在 `单程到达` 标题下方直接前置渲染 1 行琥珀色时效提示条。
2. **`web/index.html`（S3-2 + S3-3）**：
   - `turnCommand && chatPostAttempted` 场景下抑制气泡内重复 `.retry-btn`，由底部 `#command-recovery-button` 统一承接恢复（保持 `command_interruption_ui_loop21` 等契约全绿）；
   - `.travel-nav-btn` 增加 `role="button" tabindex="0"` 与 Enter/Space 键盘触发。
3. **`web/theory-showcase.js`（S3-3）**：`.ga-dock-pill` 标签按钮补齐 `aria-pressed` 并随 `setOpenState()` 同步更新。
4. **`web/company-panel.css`（S3-3）**：`.company-panel button` 增加 `:focus-visible` 焦点环，移动端 `<=480px` 将 `.company-close` 热区提升至 `36×36px`。
5. **`src/agent/templates/travel_plan_report.html`（S3-4）**：区分未选中按钮 `:hover`（浅绿底）与已选中 `[aria-pressed=true]` / `.active`（深绿实心）视觉状态。

---

## 2. 验证与线上复测结果

- **隔离验证**（`python d:\green-agent\.dev-run\startup1226s3\check.py`）：
  - 6 组 Python 回归：**22/22 passed**；
  - 11 组 Playwright/Node UI 契约套件（`travel_map_ui`、`itinerary_map_ui_20261029`、`travel_report_final_gate_20261211`、`staged_ux_studio_ui_20261218`、`company_panel_ui`、`company_panel_mount_ui`、`chat_feedback_notes_ui`、`command_interruption_ui_loop21`、`pet_companion_ui`、`codex_stream_ui_20261217`、`expert_energy_report_1220`）：**11/11 passed**。
- **受管发布**：`publish_startup1226_s3.py preflight` → `apply`（25 库热备，`run_id=7ba4a8ccb81e47f689f030f48469e3c4`）→ 常驻托管拉起 → `verify` **20/20 `all_ok=true`**，`restarts={server: 0, tunnel: 0}`。
- **真实 Chrome Computer-Use 线上复测（`https://greenagent.top`，零 LLM 费用，3/3 PASS，0 console errors / 0 warnings / 0 `[DEBUG]` logs / 0 failed requests）**：
  1. **硬刷新与控制台健康 — PASS**；
  2. **S3-1 折叠态 `单程到达` 卡片前置提示 — PASS**：重开历史会话 `明天从北京南站去南京一日游`，在 `单程到达 · 北京南站 → 南京` 标题正下方实机验通 **`⏱️ 1 日跨城提示：低碳推荐单程约 11.3 小时，当日往返建议切换对比「公共交通（含铁路） · 263分钟」。`**；
  3. **S3-3 WCAG 2.1 AA 交互属性 — PASS**：实机无障碍树验通 `.travel-nav-btn` 暴露 `button "高德导航 · 自驾"`，点击 `🎛 偏好调音台` 暴露 `aria-pressed="true"`。

---

## 3. 限制与回退

- **未改动范围**：Jev 模型/阈值、检索排序权重、`comparable_carbon.py` 排序不变量、论文文件与其他未提交工作区文件；本轮不推导自然人行为减排收益。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226_s3.py rollback`（回退至 `20261226-090703-eb2c00`）。
