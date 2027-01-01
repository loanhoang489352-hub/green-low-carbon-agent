# AI 初创公司模式 Sprint 1：真实体验与深度优化实施记录（2026-12-26）

- **对应设计文档**：`docs/design/startup-sprint1-optimization-20261226.md`
- **基线版本**：`20261225-195111-1c4a3b`（`manifest_sha256=aafd8395c007410ec575a00cce514c6e90984676e3dfa9f17634a455db7af353`）
- **上线版本**：`20261226-040759-a1ae65`（`manifest_sha256=1a96318432534dffaad7fd844d5a9c12b487d764a27fe2dfa60f2c44910e4c04`，11 个受管目标文件，675 个未变）
- **状态区分**：
  - **已设计**：`docs/design/startup-sprint1-optimization-20261226.md`
  - **已实现**：11 个受管目标文件 + 回归测试 `tests/test_startup_sprint1_20261226.py`
  - **已验证**：隔离全量验证（2,113 项 Python 测试 + 10 组 Playwright/Node UI 契约套件，0 失败）+ 20/20 本地/公网核验 + 真实 Chrome Computer-Use 线上 4/4 闭环复测
  - **已部署**：`https://greenagent.top`（本地 `127.0.0.1:8001` + Cloudflare 命名隧道常驻托管，`restarts={server: 0, tunnel: 0}`，`data-prod` 保留 25 库热备）

---

## 1. 团队分工与实际改动（11 个受管文件）

- **P0-1 家庭节能障碍切换路由**（[router.py](file:///d:/green-agent/src/agent/routing/router.py)）：在确定性规则链新增 `energy_barrier_pivot` 规则，对包含家电/节能词与障碍/替换词的语句确定性路由至 `energy_planning`，消除误落入通用出行微建议的断点。
- **P0-2 纯回忆快路径前置 + 风险门控 Reflector**（[core.py](file:///d:/green-agent/src/agent/core.py)、[tool_dispatcher.py](file:///d:/green-agent/src/agent/tool_dispatcher.py)）：`_is_pure_recall` 前移至 `chat_react` 入口（跳过 RAG/LiveSearch/Ontology/GlobalPlan/Reflexion 且 `reflect=False`）；`tool_dispatcher` 对单次只读工具成功查询（`household_profile`/`memory_search` 等）跳过冗余 2.6s Reflector 调用。
- **P1-1 `我的资料` 与 `我的记忆` 全面中文化**（[user_profile.py](file:///d:/green-agent/src/user_profile/user_profile.py)、[index.html](file:///d:/green-agent/web/index.html)、[memory-continuity.js](file:///d:/green-agent/web/memory-continuity.js)）：`[TIP]` → `💡`；`beijing` → `北京`、`peak_offpeak_usage`/`mixed` → `峰谷用电习惯`/`峰谷混用`、`money` → `省钱优先`、`推荐策略` 兴趣标签中文化、`当前限制 · cycling/ac_temp_up_1c` → `骑行`/`空调调高1°C`。
- **P1-2 首屏视觉去重 + 表单无障碍 + 清理 `[DEBUG]` + 修复 60fps 冗余重绘 + 移动端输入防裁切**（[codex-ui.css](file:///d:/green-agent/web/codex-ui.css)、[index.html](file:///d:/green-agent/web/index.html)、[codex-stream.js](file:///d:/green-agent/web/codex-stream.js)）：隐藏重复 `.welcome-pet` 保留 `#eco-companion`；补齐 14 处表单 `for`/`aria-label` 与弹窗 `role="dialog" aria-modal="true"`；收敛首屏 `[DEBUG]` 日志；缩短输入框占位文案；移除 `codex-stream.js` 冗余 `else` 分支恢复 48ms 渲染节流。
- **P1-3 节能算术一致性 + 出行路线跳过无用 Wiki + 降频 60s 后台 Wiki 同步**（[planner.py](file:///d:/green-agent/src/agent/energy/planner.py)、[core.py](file:///d:/green-agent/src/agent/core.py)、[scheduler.py](file:///d:/green-agent/src/scheduler.py)）：`ac_temp_up_1c` 按用户 `ac_temp_setting` 动态生成 `今天晚上(调到 N+1°C)`；点对点路线跳过 `wiki.read`；`sync_configured_wiki` 轮询间隔 `60s → 600s`。
- **P2-1 节能报告 4 维滑块最大余数法 100% 归一化**（[energy_plan_report.html](file:///d:/green-agent/src/agent/templates/energy_plan_report.html)）。

---

## 2. 隔离验证、受管发布与实机复测结果

- **隔离全量验证**（`python d:\green-agent\.dev-run\startup1226\check.py`）：
  - `primary_a`：793 passed；`primary_b`：869 passed（合计 primary **1,662 passed**）
  - `related`：**118 passed**
  - `company`（`AGENT_COMPANY=on`）：**333 passed**
  - 10 组 Playwright/Node UI 契约套件（含 `pet_companion_ui`、`codex_stream_ui_20261217`、`expert_energy_report_1220`、`memory_continuity_ui_20261219` 等）：**10/10 passed**
- **受管发布**：`publish_startup1226.py preflight` → `apply`（25 库热备，`run_id=3e90143dd914466f8ecbc947b61ea6f8`）→ 常驻托管拉起 → `verify` **20/20 `all_ok=true`**，`restarts={server: 0, tunnel: 0}`。
- **真实 Chrome Computer-Use 线上闭环复测（`https://greenagent.top`，4/4 PASS，0 console errors / 0 warnings / 0 `[DEBUG]` logs / 0 failed requests）**：
  1. **首屏与控制台 — PASS**：桌面端仅保留唯一 `#eco-companion` 立绘，占位文案为 `想去哪儿，或想怎么省电？`，零 `[DEBUG]` 日志。
  2. **家庭节能障碍切换（P0-1）— PASS**：输入 `今天太热了，空调不想调高1度，换个更舒服的省电办法`，正确留在家庭节能域，排除调温动作并切换推荐 `清洗空调滤网`、`洗衣机满载运行`、`冰箱温度合理设定`，同时追问临时/长期排除并写入 `当前限制 · 空调调高1°C`。
  3. **纯回忆快路径（P0-2）— PASS**：`我刚才说的我家几口人，月电费多少？` `<10s` 完成（较此前 ~47s 大幅提速），准确召回 `3口人，月电费260元`，零冗余意图卡/进度卡。
  4. **`我的资料` 与 `我的记忆` 中文化（P1-1）— PASS**：`北京`、`峰谷用电习惯`/`峰谷混用`、`省钱优先`、`💡 关注领域 🚌 💡 🛒 ☀️`（无 `[TIP]`）、中文 `推荐策略`、`当前限制 · 骑行` 与 `当前限制 · 空调调高1°C` 全部实机验通。

---

## 3. 限制、Sprint 2 候选项与回退

- **未改动范围**：Jev 模型/阈值、检索排序权重/模型、`comparable_carbon.py` 碳排核算口径、论文文件与其他未提交工作区文件；本轮仅验证技术与交互闭环，不推导自然人行为减排收益。
- **Sprint 2 候选项（来自实机体验留痕）**：
  1. 多站行程一键接受 3 站草稿（减少 5 轮串行补槽）；
  2. 1 日跨城行程时效可行性提示（避免 11.3h 普快与 4.4h 高铁在 1 日游场景造成体感落差，同时严格保持 `comparable_carbon.py` 核算诚实性）；
  3. `今天不想骑行` 会话级作用域 vs 跨任务旅行报告一致性、以及旅行报告 `出发城市 → 南京` 占位文案替换为真实出发地。
- **回退命令**：`python d:\green-agent\scripts\publish_startup1226.py rollback`（回退至 `20261225-195111-1c4a3b`）。
