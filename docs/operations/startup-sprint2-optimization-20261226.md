# AI 初创公司模式 Sprint 2：实施与线上闭环复测记录（2026-12-26）

- **对应设计文档**：`docs/design/startup-sprint2-optimization-20261226.md`
- **基线版本**：`20261226-040759-a1ae65`（`manifest_sha256=1a96318432534dffaad7fd844d5a9c12b487d764a27fe2dfa60f2c44910e4c04`）
- **上线版本**：`20261226-090703-eb2c00`（`manifest_sha256=a940e784521e6b0601775a157019e7c6c441798751a166715bf5f60bb9a9f71c`，5 个受管目标文件，681 个未变）
- **状态区分**：
  - **已设计**：`docs/design/startup-sprint2-optimization-20261226.md`
  - **已实现**：5 个受管目标文件 + 回归测试 `tests/test_startup_sprint2_20261226.py`
  - **已验证**：隔离全量验证（2,119 项 Python 测试 + 10 组 Playwright/Node UI 契约套件，0 失败）+ 20/20 本地/公网核验 + 真实 Chrome Computer-Use 线上闭环复测
  - **已部署**：`https://greenagent.top`（本地 `127.0.0.1:8001` + Cloudflare 命名隧道常驻托管，`restarts={server: 0, tunnel: 0}`，`data-prod` 保留 25 库热备）

---

## 1. 实际改动清单（5 个受管文件）

1. **`src/agent/travel_reporter.py`（S2-1）**：多站行程 HTML 报告优先从 `trip["arrival_plan"]` 回退读取真实 `origin` 与 `weather`，并将 `if_then["cue"]` 中字面占位 `"出发城市"` 替换为真实出发地（如 `北京南站`）。
2. **`src/agent/travel/handler.py`（S2-2）**：保留 `comparable_carbon.py` 与 `city_arrival_options` 低碳优先排序不变量；在 `render_city_arrival_options()` 中为 1 日跨城行程（当首项单程 `>= 360 分钟` 且存在 `<= 300 分钟` 更快班次时）补充 1 行诚实时效可行性提示。
3. **`web/index.html`（S2-3）**：在 `travelCarbonLabel(route)` 同步 `report.js` 的零排放边界规则（`carbon_status === 'available_boundary_limited' && carbon_kg === 0` → `0 kg（仅车辆直接运行）`），消除 `0.0000 kg （口径待核实）`。
4. **`src/agent/energy/handler.py`（S2-4）**：写库刷新后更新 `work.main_profile = fresh`，在 `execute()` 后续 3 处直接复用缓存画像，消除单轮 3 次冗余 `get_profile(..., refresh=True)` SQLite 读取。
5. **`src/agent/core.py`（S2-5）**：去除 `chat_react` 中与 `ContextPack` 重复的独立 `[用户画像]` 系统提示块，降低 Prompt Token 膨胀。

---

## 2. 验证与线上复测结果

- **隔离全量验证**（`python d:\green-agent\.dev-run\startup1226s2\check.py`）：
  - `primary_a`：795 passed；`primary_b`：870 passed（合计 primary **1,665 passed**）
  - `related`：**118 passed**
  - `company`（`AGENT_COMPANY=on`）：**336 passed**
  - 10 组 Playwright/Node UI 契约套件：**10/10 passed**
- **受管发布**：`publish_startup1226_s2.py preflight` → `apply`（25 库热备，`run_id=53d4dc533ae448c2ac9ae640fb42af35`）→ 常驻托管拉起 → `verify` **20/20 `all_ok=true`**，`restarts={server: 0, tunnel: 0}`。
- **真实 Chrome Computer-Use 线上复测（`https://greenagent.top`，0 console errors / 0 warnings / 0 `[DEBUG]` logs / 0 failed requests）**：
  - **S2-1 旅行 HTML 报告真实出发地与天气 — PASS**：实机打开 `travel_plan_20261226_172831_56cc232db84d43.html`，`出发准备` 已显示 **`出发前 10 分钟确认天气与班次（北京南站 → 南京）`**，Hero 天气已显示 **`晴 · -4.8°C`**，0 报错。
  - **S2-3 骑行碳排边界文案 — PASS**：实机对话卡片骑行路段显示 **`碳排情景：0 kg（仅车辆直接运行）`**。
  - **纯回忆冒烟 — PASS**：`<10s` 完成，准确召回 `3口人 / 260元`，无冗余卡片。

---

## 3. 局限、Sprint 3 观察项与回退

- **Sprint 3 候选项**：
  1. 对话内 `单程到达` 卡片折叠前仍可将 679 分钟普快标为 `推荐`，而 1 日游时效提示在 `展开完整回答` 内部，可在卡片头部直接透出；
  2. 多站行程的一键接受 3 站草稿（减少串行选站次数）。
- **未改动范围**：Jev 模型/阈值、检索排序权重、`comparable_carbon.py` 排序不变量、论文文件与其他未提交工作区文件；本轮不推导真实自然人长期行为减排收益。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226_s2.py rollback`（回退至 `20261226-040759-a1ae65`）。
