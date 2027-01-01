# AI 初创公司模式 Sprint 4：记忆语义去重、节能并行取证、日常行动中文化与移动端记忆入口方案（2026-12-26）

- **基线版本**：`20261226-093818-682c04`（`manifest_sha256=ca4d69cef7f993eb2388dd7e2be2aed204a0bdea9aab7d614383b17adbe0c136`）
- **状态**：已设计（待实施、隔离验证、受管发布与实机复测）
- **严格不改动范围**：Jev 模型/阈值、检索排序权重/模型、`comparable_carbon.py` 排序不变量、论文文件与其他未提交工作区文件。

---

## 1. Sprint 4 目标与证据（5 个受管目标文件）

1. **S4-1 消除记忆矛盾文案（`已确认自驾低碳出行方案`）与重复里程碑去重**（`src/memory/codex_memory.py`、`web/memory-continuity.js`）
   - **实机证据**：`我的记忆` 出现 `已确认自驾低碳出行方案`（自驾与低碳自相矛盾），且同类 `已确认低碳出行方案` 连续重复多条。
   - **方案**：
     - `codex_memory.py:127-128`：当 `route_mode` 包含 `自驾`/`打车`/`网约车`/`出租车` 时记录为 `已确认{route_mode}出行方案`，仅对公交/地铁/骑行/步行/高铁等保留 `低碳`；
     - `web/memory-continuity.js:433-434`：`我的记忆` 列表按 `content` 合并重复项（保留最新一条，若重复 `>=2` 次附加 `（共 N 次）`），不影响删除/更正操作。
2. **S4-2 `EnergyHandler.execute()` 独立只读上下文并行拉取**（`src/agent/energy/handler.py`）
   - **CTO 遥测证据**：`ContextBuilder().build(...)` 与 `prepare_wiki_context(...)` 互不依赖却串行阻塞推理前链路。
   - **方案**：使用有界 `ThreadPoolExecutor(max_workers=2)` 并行执行两项只读取证，异常时安全降级回退，零语义变更。
3. **S4-3 `_handle_daily_action` 难度字段中文化**（`src/agent/core.py`）
   - **实机证据**：日常行动卡片输出英文 `难度 easy`。
   - **方案**：映射 `easy` → `容易`、`medium` → `适中`、`hard` → `进阶`。
4. **S4-4 移动端 `390×844` 工具栏防溢出保留 `记忆` 入口**（`web/codex-ui.css`）
   - **实机证据**：390px 移动端 `.chat-tools` 工具栏不换行导致右侧 `#memory-open-btn`（`记忆`）被挤出视口。
   - **方案**：在 `@media (max-width: 760px)` 中为 `body .chat-tools` 增加 `flex-wrap: wrap; gap: 4px;` 并微调 `.tool-btn` 内边距，确保 `记忆` 入口在 390px 清晰可见。

---

## 2. 验证与回退

- **单元测试**：新增 `tests/test_startup_sprint4_20261226.py` 覆盖全部 4 项改动。
- **隔离验证**：`python d:\green-agent\.dev-run\startup1226s4\check.py`（7 组 Python 回归 + 11 组 Playwright/Node UI 契约套件，含 `memory_continuity_ui_20261219`）。
- **受管发布与复测**：`scripts/publish_startup1226_s4.py` 执行 `build` → `preflight` → `apply`（25 库热备）→ 常驻托管 → `verify`（20/20）→ 真实 Chrome Computer-Use 复测 `我的记忆` 去重与 390px 移动端 `记忆` 按钮可见性。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226_s4.py rollback`（回退至 `20261226-093818-682c04`）。
