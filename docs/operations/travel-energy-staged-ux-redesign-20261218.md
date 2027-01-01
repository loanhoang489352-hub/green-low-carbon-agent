# 低碳出行与个性化家庭节能 · 全生命周期重构与渐进式呈现实施与上线记录（2026-12-18）

- **对应设计文档**：[docs/design/travel-energy-staged-ux-redesign-20261218.md](../design/travel-energy-staged-ux-redesign-20261218.md)（用户批复：**全选 A** — `U1=A, U2=A, U3=A, U4=A`）
- **候选与热备回执**：`.dev-run/staged-ux-20261218/candidate_receipt.json`
- **双端公网核验回执**：`.dev-run/staged-ux-20261218/live_verification_receipt.json`
- **人工核验视觉截图**：`.dev-run/staged-ux-20261218/01_energy_draft_desktop.png` ~ `06_mobile_390_confirmed.png`

---

## 1. 状态分层（设计 / 已实现 / 已验证 / 已部署）

| 能力模块 | 设计 | 已实现 | 已验证 | 已部署 |
|---|---|---|---|---|
| **家庭节能四阶段状态机（`intake → draft → confirmed → post_action`）** | 完成（U2-A） | `src/agent/energy/handler.py`、`src/agent/energy/presentation.py`、`src/agent/core.py`、`src/server/routers/chat.py`、`src/server/routers/utility_prefs.py`：新增 `plan_stage`/`plan_status`/`plan_id`；`draft` 零早泄（不发 `behavior_scaffold`/`belief_projection`/HTML）；确认后 `household_plans.status='active'` 并绑定真实 `plan_id`；修复 `handler.py:154` vs `178` 信念落盘顺序 Bug；修复补数结束跳过草稿直奔最终报告问题与重复追问；新增 `energy_confirm` 结构化动作与自然语言确认；修复障碍错误文案 | 新增 6 项生命周期单测 + 173 项回归（共 **179 passed, 0 failed**） | 已上线 `20261218-175102-15c58c` |
| **低碳出行三阶段状态机与 Harness 诚信门禁（`intake → choosing → confirmed`）** | 完成（U1-A） | `src/agent/travel/skills/base.py`、`catalog.py`、`harness.py`、`route_handler.py`、`handler.py`、`presentation.py`、`travel_reporter.py`、`core.py`：`resolve_travel_stage()` 统一判定阶段；`TravelBehaviorClosureSkill` 仅在 `confirmed` 执行；`Verify → Repair` 先于 `TravelHTMLReporter` 执行并传入真实 `G1–G6` 门禁（未核验默认 `False`，彻底消灭假绿章与多日选点草稿写盘）；`TravelPreferenceRankerSkill` 重排后同步刷新正文；`_render_routes` 结论与天气前置、剔除 `[碳:..]` 调试串；新增 `travel_route_confirm` 零额外地图调用确认与 `ExposureChoiceLedger.record_choice`；修复跨城中段斜体注脚与“已确认住宿”标题 | `test_travel_energy_staged_lifecycle_20261218.py` + `test_route_handler_loop13.py` (48/48) + `test_travel_multiskill_harness_20261217.py` (12/12) + `test_travel_calculation_evidence_20261115.py` (12/12) 全过 | 已上线 `20261218-175102-15c58c` |
| **前端五槽位 DOM + 44px 折叠 4-Tab 统一工作室** | 完成（U3-A / U4-A） | `web/index.html`、`web/codex-ui.css`、`web/energy-report.js`（v2：移除 `host.prepend` 420px 顶置 iframe，改按需零脚本沙箱弹窗与离线下载）、`web/energy-card.js`（初版确认条 + 确认态原地联动重排）、`web/utility-mixer.js`（v3：支持跨城 `itinerary.strategies`、原地联动节能卡与高德地图焦点、不静默覆盖本轮权重）、`web/codex-stream.js`（停止在节能/出行把 If-Then 楔入正文与轨迹之间）、`web/theory-showcase.js`（v2：严格阶段门控、默认 44px 折叠交互停靠栏、4 Tab 统一表面、唯一 HTML 报告入口、**出行/节能分域独立 6 类障碍文案**、修复 `.message-feedback` 始终垫底、修复高德导航动态模式 `bus/ride/walk/car`） | **4 套无头 Edge 浏览器套件全过**（`staged_ux_studio_ui_20261218.cjs`、`chat_mixer_theory_ui_20261218.cjs`、`codex_stream_ui_20261217.cjs`、`enterprise_ui_reports_20261217.cjs`），桌面 `1440/1280px` 与手机 `390/360px` 0 报错 / 0 横向溢出，并完成 6 张实景截图视觉核验（期间现场发现并修正了 Tab 胶囊切换瞬态过渡泛灰问题） | 已上线 `20261218-175102-15c58c` |

---

## 2. 实际变更清单（受管发布 19 项运行时目标文件）

- **后端（12 项）**：
  `src/agent/energy/presentation.py`、`src/agent/energy/handler.py`、`src/agent/travel/presentation.py`、`src/agent/travel/route_handler.py`、`src/agent/travel/handler.py`、`src/agent/travel/skills/base.py`、`src/agent/travel/skills/catalog.py`、`src/agent/travel/harness.py`、`src/agent/travel_reporter.py`、`src/agent/core.py`、`src/server/routers/chat.py`、`src/server/routers/utility_prefs.py`
- **前端（7 项）**：
  `web/energy-report.js`、`web/energy-card.js`、`web/utility-mixer.js`、`web/codex-stream.js`、`web/theory-showcase.js`、`web/codex-ui.css`、`web/index.html`（静态资源版本统一升级为 `?v=20261218.4`）
- **测试（3 项，仅仓库验收用不入运行时包）**：
  新增 `tests/test_travel_energy_staged_lifecycle_20261218.py`、`tests/staged_ux_studio_ui_20261218.cjs`；更新 `tests/test_chat_mixer_ladder_20261218.py`、`tests/chat_mixer_theory_ui_20261218.cjs`。
- **严格未触碰**：Jev 模型/配置/阈值（J1–J4 仍待用户另行拍板）；暂停中的论文原稿；4 项无关未提交工作区文件（`src/memory/short_term.py`、`src/agent/commands.py`、`knowledge_base/sources.json`、`knowledge_base/增量更新/update_log.json`）；`greenagent.top`、命名隧道、DNS、端口 `8001` 与既有生产数据。

---

## 3. 测试与验收结果

1. **Python 单元测试与核心回归**：**`179 passed, 0 failed`**
   - 覆盖 `test_travel_energy_staged_lifecycle_20261218.py`（6 项新测）、`test_route_handler_loop13.py`（48 项）、`test_travel_multiskill_harness_20261217.py`（12 项）、`test_energy_handler_loop12.py`（25 项）、`test_energy_fast_response.py`（10 项）、`test_household_constraints_loop30.py`（26 项）、`test_chat_mixer_ladder_20261218.py`（12 项）、`test_enterprise_evolution_20261217.py`（14 项）、`test_codex_cognitive_engine_20261218.py`（5 项）、`test_travel_calculation_evidence_20261115.py`（12 项）、`test_chat_experience_asset.py`（9 项）。
   - 首跑即拦截两处科学口径措辞差异（`骑行适宜度 未知`、`情景碳排差值（相对自驾）`）并立即修正复验全绿。
2. **无头 Edge 端到端与视觉截图验收（4 套全过）**：
   - `staged_ux_studio_ui_20261218.cjs`：逐一断言节能 `draft`（0 iframe / 0 滑块 / 0 工作室 / 0 重复推荐 / 反馈栏垫底）、节能 `confirmed`（44px 折叠停靠栏 / 1 份报告入口 / 滑块原地联动节能卡 / 真实 `plan_id` 打卡 / 按需沙箱弹窗）、出行 `choosing`（同城+跨城选点 0 早泄 / 确认出发按钮）、出行 `confirmed`（滑块原地重排路线卡并调用 `selectTravelRoute` 联动地图 / 出行专属障碍文案零串台 / 跨城 `strategies` 解锁调音台），并人工核验 6 张桌面与 390px 手机截图。
   - `chat_mixer_theory_ui_20261218.cjs`、`codex_stream_ui_20261217.cjs`、`enterprise_ui_reports_20261217.cjs` 全绿。

---

## 4. 受管生产发布与双端核验回执

- **基础版本**：`20261218-091656-fea398`
- **当前线上版本**：**`20261218-175102-15c58c`**（`run_id=d049ac1621064e3a8d5afe24e08d8a2f`）
- **完整性与热备**：总文件 `656` 个 = `19` 目标文件 + `637` 非目标文件（逐一验证与基线 SHA256 字节一致）；`manifest_sha256 = c9b59d14745b7b58bbbbaa7c95de55af2bc065ca0ed2c7287b837906cb214ac3`；全部 **24** 个生产 SQLite 库在线热备至 `data-prod\.maintenance-backups\pre-staged-ux-20261218-175102` 且 `PRAGMA quick_check = ok`。
- **双端公网核验（`all_ok: true`）**：
  - `public_server.py status`：`status=running`、`supervisor_alive=true`、`local_ready=true`、`public_url=https://greenagent.top`、`restarts={server:0, tunnel:0}`。
  - 本机 `http://127.0.0.1:8001` 与公网 `https://greenagent.top`：`/api/ready` 均为 `200`，全部 **7** 项新静态前端资源（`?v=20261218.4`）SHA256 100% 匹配，全部 **5** 项受保护接口匿名返回 `401`。

### 回退步骤
停止监督器（`scripts\public_server.py stop`）→ `Copy-Item .dev-run\staged-ux-20261218\release.json.prev-20261218-091656-fea398 .public-run\release.json -Force` → 重启监督器（`scripts\public_server.py run`）。

---

## 5. 诚实局限与下一步
- 本次验收覆盖隔离后端逻辑、四套无头 Edge 端到端渲染与双端静态/健康/鉴权核验，**不代表真人长期行为采纳或实测减排收益**；
- 生产环境登录后的真实账号完整多轮对话建议用户在 `https://greenagent.top` 强刷新（`Ctrl+F5`）后实测体验；
- Jev OpenRouter `HTTP 403`（每轮白等 1.0–4.4s）按约定仍保持原状，待你另行拍板 [jev-deep-optimization-20261218.md](../design/jev-deep-optimization-20261218.md) 中的 J1–J4 方案；论文同步继续保持暂停。
