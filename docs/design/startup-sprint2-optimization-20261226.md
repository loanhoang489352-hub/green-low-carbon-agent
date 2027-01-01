# AI 初创公司模式 Sprint 2：旅行报告真实信息回填、一日跨城时效提醒与后端降本提速方案（2026-12-26）

- **基线版本**：`20261226-040759-a1ae65`（`manifest_sha256=1a96318432534dffaad7fd844d5a9c12b487d764a27fe2dfa60f2c44910e4c04`）
- **状态**：已设计（待实施、隔离验证、受管发布与实机复测）
- **严格不改动范围**：Jev 模型/阈值、检索排序权重/模型、`comparable_carbon.py` 碳排核算与排序不变量、论文文件与其他未提交工作区文件。

---

## 1. Sprint 2 目标与证据（5 个受管目标文件）

1. **S2-1 旅行 HTML 报告真实出发地与天气回填**（`src/agent/travel_reporter.py`）
   - **实机证据**：南京多站旅行 HTML 报告中，`出发准备` 卡片显示字面占位 `（出发城市 → 南京）`，且 Hero 显示 `未取得实时天气`。
   - **方案**：在 `render_travel_plan()` 中优先从 `trip.get("arrival_plan")` 回退读取真实 `origin`（如 `北京南站`）与 `weather`，并将 `if_then["cue"]` 中字面 `"出发城市"` 替换为真实 `origin`。
2. **S2-2 一日跨城行程时效可行性诚实提示**（`src/agent/travel/handler.py`）
   - **实机证据**：`北京南站 → 南京` 1 日游场景中，`comparable_carbon.py` 按同口径最低碳排将 677 分钟（11.3h）普快列为第 1 项，263 分钟（4.4h）高铁列为第 2 项。
   - **方案**：**完全保留 `comparable_carbon.py` 与 `city_arrival_options` 的低碳优先排序不变量**；仅在 `render_city_arrival_options()` 中，当行程为 1 日游且第 1 项单程时长 `>= 360 分钟`、同时存在 `<= 300 分钟` 的更快班次时，附加 1 行诚实可行性提示（`提示：本次为 1 日跨城行程，低碳优先方案单程约 X.X 小时，如当日往返建议优先核对「时间优先」高铁班次。`）。
3. **S2-3 对话卡片零排放边界诚实展示**（`web/index.html`）
   - **实机证据**：南京市内骑行路段卡片显示 `0.0000 kg （口径待核实）`，与 `report.js` 的 `0 kg（仅车辆直接运行）` 不一致。
   - **方案**：在 `travelCarbonLabel(route)` 中同步 `report.js` 规则：当 `route.carbon_status === 'available_boundary_limited' && route.carbon_kg === 0` 时返回 `'0 kg（仅车辆直接运行）'`。
4. **S2-4 消除 `EnergyHandler` 单轮 3 次冗余 `get_profile(refresh=True)` 读取**（`src/agent/energy/handler.py`）
   - **CTO 遥测证据**：单次家庭节能回合重复调用 5 次 `profile_manager.get_profile(..., refresh=True)`。
   - **方案**：在写库刷新后更新 `work.main_profile = fresh`，在 `execute()` 后续 3 处直接复用 `work.main_profile`（零语义变化，减少 3 次 SQLite/文件读取）。
5. **S2-5 `chat_react` 去除重复 `[用户画像]` 系统提示块**（`src/agent/core.py`）
   - **CTO 遥测证据**：`chat_react` 中位输入 Token 达 4,732（38:1 输入输出比），其中 `[用户画像]` 块与 `ContextPack` 重复注入同一份画像。
   - **方案**：`ContextPack` 已承载完整画像时不再额外拼装重复的 `[用户画像]` 块，保留 `[与当前目标相关的已确认画像数据]` 与 `stage_guidance`。

---

## 2. 验证与回退

- **单元测试**：新增 `tests/test_startup_sprint2_20261226.py` 覆盖全部 5 项改动。
- **隔离全量验证**：`python d:\green-agent\.dev-run\startup1226s2\check.py`（离线隔离 `DATA_DIR`、`ENV_FILE=empty.env`、`HF_HUB_OFFLINE=1`）。
- **受管发布与复测**：`scripts/publish_startup1226_s2.py` 执行 `build` → `preflight` → `apply`（25 库热备）→ 常驻托管 → `verify`（20/20）→ 真实 Chrome Computer-Use 复测。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226_s2.py rollback`（回退至 `20261226-040759-a1ae65`）。
