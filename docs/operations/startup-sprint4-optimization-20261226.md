# AI 初创公司模式 Sprint 4：实施与线上闭环复测记录（2026-12-26）

- **对应设计文档**：`docs/design/startup-sprint4-optimization-20261226.md`
- **基线版本**：`20261226-093818-682c04`（`manifest_sha256=ca4d69cef7f993eb2388dd7e2be2aed204a0bdea9aab7d614383b17adbe0c136`）
- **上线版本**：`20261226-095705-0e3a80`（`manifest_sha256=5fdcceb07cab0f85850db00f2e3aff264008ab8db51cf787a9dc25daf1e69a27`，5 个受管目标文件，681 个未变）
- **状态区分**：
  - **已设计**：`docs/design/startup-sprint4-optimization-20261226.md`
  - **已实现**：5 个受管目标文件 + 回归测试 `tests/test_startup_sprint4_20261226.py`
  - **已验证**：10 组 Python 回归（48/48）+ 9 组 Playwright/Node UI 契约套件全绿 + 20/20 本地/公网核验 + 真实 Chrome Computer-Use 线上复测
  - **已部署**：`https://greenagent.top`（本地 `127.0.0.1:8001` + Cloudflare 命名隧道常驻托管，`restarts={server: 0, tunnel: 0}`，`data-prod` 保留 25 库热备）

---

## 1. 实际改动清单（5 个受管文件）

1. **`src/memory/codex_memory.py`（S4-1）**：自驾/打车/网约车/出租车确认里程碑记录为 `已确认{route_mode}出行方案`，不再生成矛盾的 `已确认自驾低碳出行方案`。
2. **`web/memory-continuity.js`（S4-1）**：`我的记忆` 列表按内容合并重复未置顶里程碑并展示 `（共 N 次）`。
3. **`src/agent/energy/handler.py`（S4-2）**：`EnergyHandler.execute()` 使用有界 `ThreadPoolExecutor(max_workers=2)` 并行拉取独立的 `ContextBuilder().build()` 与 `prepare_wiki_context()`（异常自动回退串行）。
4. **`src/agent/core.py`（S4-3）**：`_handle_daily_action` 将难度 `easy/medium/hard` 中文化为 `容易/适中/进阶`。
5. **`web/codex-ui.css`（S4-4）**：`@media (max-width: 760px)` 下为 `body .chat-tools` 增加 `flex-wrap: wrap; gap: 4px;` 与紧凑 `.tool-btn`。

---

## 2. 验证与线上复测结果

- **隔离验证**（`python d:\green-agent\.dev-run\startup1226s4\check.py`）：
  - 10 组 Python 回归：**48/48 passed**；
  - 9 组 Playwright/Node UI 契约套件（含 `memory_continuity_ui_20261219`、`expert_energy_report_1220`、`travel_map_ui`、`pet_companion_ui`、`codex_stream_ui_20261217` 等）：**9/9 passed**。
- **受管发布**：`publish_startup1226_s4.py preflight` → `apply`（25 库热备，`run_id=6cfaccc0edae47d19dc631ed253e8a0a`）→ 常驻托管拉起 → `verify` **20/20 `all_ok=true`**，`restarts={server: 0, tunnel: 0}`。
- **真实 Chrome Computer-Use 线上复测（`https://greenagent.top`，零 LLM 费用，0 console errors / 0 warnings / 0 `[DEBUG]` logs / 0 failed requests）**：
  1. **硬刷新与控制台健康 — PASS**；
  2. **S4-1 `我的记忆` 重复项去重 — PASS**：实机显示 **`已确认家庭节能方案（共 2 次）`**、**`已确认低碳出行方案（共 3 次）`**；
  3. **移动端 `390×844` 输入框占位 — PASS**：`想去哪儿，或想怎么省电？` 单行完整展示、无垂直裁切与内部滚动条；
  4. **S4-4 移动端 `390×844` `#memory-open-btn` 可见性 — 待下轮排查**：实机 390px 下 `.chat-tools` 仍仅显示 `+ 新对话 / 历史对话 / 笔记`，需在后续切片排查被更晚加载样式或移动脚本隐藏的具体原因。

---

## 3. 限制与回退

- **未改动范围**：Jev 模型/阈值、检索排序权重、`comparable_carbon.py` 排序不变量、论文文件与其他未提交工作区文件；本轮不推导自然人行为减排收益。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226_s4.py rollback`（回退至 `20261226-093818-682c04`）。
