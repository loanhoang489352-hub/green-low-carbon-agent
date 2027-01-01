# 真实线上 Computer-Use 全链路审计与修复实施记录（2026-12-25）

- **对应设计文档**：`docs/design/live-cu-optimization-20261225.md`
- **基线版本**：`20261224-140332-70ccb7`（`manifest_sha256=e7678418fc441c3153a51a96e43a487b66d6c118218d9fdae6bfb7af36a8cdff`）
- **最终上线版本**：`20261225-131225-822d7a`（`manifest_sha256=3505d3e80e1d87ed3af24c005d6b98645b7fdaed781a2c3b88347f616cc4e827`，经由 `cu1225` `20261225-010518-da84c2` → `cu1225-r2` `20261225-131225-822d7a` 两阶段受管发布）
- **状态区分**：
  - **已设计**：`docs/design/live-cu-optimization-20261225.md`
  - **已实现**：7 个受管目标文件 + 回归测试 `tests/test_live_cu_fixes_20261225.py` + 更新 `tests/chat_feedback_notes_ui.cjs`
  - **已验证**：隔离全量验证（2,097 项 Python 测试 + 29 组 Node/Playwright UI 套件，0 失败）+ 20/20 本地/公网核验 + 真实 Chrome Computer-Use 线上闭环复测
  - **已部署**：`https://greenagent.top`（本地 `127.0.0.1:8001` + Cloudflare 命名隧道常驻托管，`restarts={server: 0, tunnel: 0}`，`data-prod` 保留完整热备）

---

## 1. 线上 Computer-Use 发现的问题与实际改动

### P0：家庭节能草稿 `finalize` 崩溃（真实 DeepSeek 响应必现）
- **初轮根因**：`src/agent/energy/handler.py` 在 `work.llm_explanation` 非空时访问不存在的 `work.state`（`AttributeError`）。
- **二级根因（首轮上线后 Computer-Use 复测捕获）**：在 `EnergyHandler.finalize` 中直接调用 `state_store.load_for_update` + `state_store.save` 导致 SQLite 乐观锁版本号递增，使外层 `core.py` 结束回合保存 STM 时抛出 `StateConflict`（生产日志运行 `sr_o2svmngcPLm2sAjuXH5Lg6Ty`）。
- **最终修复**（`src/agent/energy/handler.py`）：`EnergyHandler` 严格保持对 `state_store` 只读，使用线程安全的进程内有界缓存 `_DRAFT_EXPLANATION_CACHE`（上限 256 条，按 `(user_id, plan_id)` 键索引）在草稿生成与确认阶段之间复用 `llm_explanation` 与 `llm_reasoner_meta`，彻底消除 `AttributeError` 与 `StateConflict`。

### P1：高优先级体验与功能缺陷
1. **`web/eco-companion-v1.png` 体积过大**：原图 `2,380,962 B`（1024×1536）导致冷启动首屏卡顿与半截解码；压缩重采样为 **`24,662 B`**（213×320 RGBA 调色板 PNG，缩减 **99.0%**）。
2. **`web/index.html` 鉴权报错与标题 Bug**：修复 `handleLogin` 与 `handleRegister` 中两处 `res.status`（`ReferenceError: res is not defined`）为 `response.status`；`switchAuthTab` 同步更新 `.auth-modal-header h2` 标题文案。
3. **`web/index.html` 出行卡片碳排显示**：重构 `travelCarbonLabel`，在保持对 `partial`/未知/非法区间严格显示 `信息不足`/`未量化（信息不足）` 的前提下，对有效 `carbon_kg_range` 诚实渲染情景估算与情景范围（如 `2.036 kg CO₂/人·次（情景估算）`），并同步更新 `tests/chat_feedback_notes_ui.cjs`。
4. **`src/agent/travel/route_handler.py` 骑行排除一致性**：在 `_render_routes`、`_route_advice` 与快捷回复按钮中根据 `excluded_modes` 过滤已排除方式并提示 `已按你的要求排除：骑行`。

### P2：报告交互与回忆体验打磨
1. **`src/agent/travel_reporter.py`**：中文化排除方式徽标（`cycling` → `骑行` 等）。
2. **`src/agent/templates/travel_plan_report.html`**：引入最大余数法权重归一化保证滑块权重恒等于 **100%**（修复 `88% + 13% = 101%`）；为 `!available(d)` 的 `不计分` 滑块设置 `disabled` 与 `value="0"`。
3. **`src/agent/core.py`**：在 `chat_react` 路径扩展纯历史回忆判定（含 `刚才/刚刚/前面/上一轮/说过/提过`），避免在纯回忆问答上附加 `behavior_scaffold`。

---

## 2. 隔离验证与受管发布记录

### 2.1 `cu1225`（`20261225-010518-da84c2`，7 个目标文件）
- **命令**：`python d:\green-agent\.dev-run\cu1225\check.py`（隔离 `DATA_DIR`、`ENV_FILE=empty.env`、`HF_HUB_OFFLINE=1`）
- **结果**：
  - `primary`: **1,654 passed**（0 failed）
  - `related`: **118 passed**（0 failed）
  - `company`: **325 passed**（0 failed）
  - Node/Playwright UI 套件：**29/29 passed**（含 `chat_feedback_notes_ui.cjs`、`expert_energy_report_1220.cjs` 等）
- **受管发布**：`publish_cu1225.py preflight` → `apply`（25 库热备）→ `verify` **20/20** `all_ok=true`。

### 2.2 `cu1225-r2`（`20261225-131225-822d7a`，2 个目标文件：`energy/handler.py`, `core.py`）
- **命令**：`python d:\green-agent\.dev-run\cu1225r2\check.py`
- **结果**：targeted 回归 **12/12 passed**（含 `StateConflict` / `state_store.save` 静态与行为守卫断言）。
- **受管发布**：`publish_cu1225_r2.py preflight` → `apply`（25 库热备，`run_id=d89d9961c9c54407a74dfaae7a933df7`）→ 常驻托管守护进程启动 → `verify` **20/20** `all_ok=true`，`restarts={server: 0, tunnel: 0}`。

---

## 3. 真实 Chrome Computer-Use 线上闭环复测结果（`20261225-131225-822d7a`）

在已登录的真实 Chrome 会话中对 `https://greenagent.top` 执行端到端复测，主应用、线上家庭节能 HTML 报告、线上低碳出行 HTML 报告全程 **0 console errors / 0 console warnings / 0 failed network requests**：

1. **冷加载与静态资源（P1）— PASS**：`/eco-companion-v1.png` 确认 `24,662 B`（`200 OK`），首屏秒开无半截解码。
2. **Journey B 家庭节能草稿 → 确认 → 交互式 HTML 报告（P0）— PASS**：
   - 草稿生成（~34s）无 `StateConflict`/`INTERNAL` 报错，正确采用渐进披露（`初版方案 · 待确认`）；
   - 点击确认（<10s）解锁执行面板并成功生成线上 HTML 报告；
   - 家庭节能 HTML 报告全部交互通过：无 `tailwind.js` 外部依赖、零 FOUC 编辑风 CSS、吸顶跳转导航与打印按钮、勾选行动联动更新 SVG 进度环（`0 → 1 / 8 项`）、SVG 电/水/气柱图、4 维效用滑块实时重排并严格归一化为 100%（`48%+22%+19%+11%`）、24h 峰谷时间带滑块联动更新情景年省费（`¥421/年 → ¥722/年`）、障碍标签实时切换 Hero 与退路文案。
3. **Journey A 出行卡片碳排 & 旅行 HTML 报告（P1 + P2）— PASS**：
   - 路线卡片正确展示真实碳排（如 `2.036 kg CO₂/人·次（情景估算）`），不再显示 `信息不足`；
   - 旅行 HTML 报告 3 项修复全过：`已排除 骑行` 中文徽标、`不计分` 滑块锁定 `disabled` 且 `value="0"`、点击 `赶时间` 后权重严格合计 `100%`（`88% + 12%`）。

---

## 4. 边界、局限与待跟进项（下一步）

- **未改动范围**：未修改 Jev 模型/阈值、未修改检索排序权重与模型、未同步论文文件（遵循暂停论文同步约定）、未触碰无关未提交工作区文件。
- **行为收益声明**：本轮验收仅证明线上技术链路、计算展示与交互可用，不推导真实自然人长期行为减排收益。
- **Computer-Use 识别的剩余低优先级优化项（留待下轮小切片处理）**：
  1. `[P2]` 纯回忆问句路由至 `知识库/Wiki` QA 路径时仍会附带 `行动执行意图卡`，需在 QA 路径补齐同样的纯回忆抑制判断；
  2. `[P2]` 首轮出行输入直接包含 `今天不想骑行` 时，路线卡片与旅行 HTML 报告已排除骑行，但 Markdown 摘要/`出行提示`/快捷回复芯片仍会透出 `骑行`（因当前轮抽取的排除项晚于摘要渲染）；
  3. `[P3]` 家庭节能 HTML 报告细节打磨（ISO 时间戳格式化、画像溯源将 `money` 映射为 `省钱优先`、默认对比标签与用户所选优先级对齐）及确认驾车摘要重复文案 `费用 费用未知`。

---

## 5. 回退方案

- 回退至 `cu1225`（`20261225-010518-da84c2`）：`python d:\green-agent\scripts\publish_cu1225_r2.py rollback`
- 如需进一步回退至 `expert1224`（`20261224-140332-70ccb7`）：`python d:\green-agent\scripts\publish_cu1225.py rollback`
- 若 Windows Job Object 导致受管守护进程退出，补执行 `python d:\green-agent\scripts\public_server.py run` 并核验 `public_server.py status`。
