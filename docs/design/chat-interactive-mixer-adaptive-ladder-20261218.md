# 聊天内偏好调音台、打卡驱动能力阶梯与论文理论全透视升华设计（2026-12-18）

## 1. 目标与只读核查依据

用户反馈：在聊天中看不到“权重滑块实时重排”，同时要求“难度阶梯随打卡调整”真正生效，并进一步极致升华论文创新点与各大行为/决策理论在 Agent 中的应用与可视化凸显效果。

只读核查（2026-12-18，对照源码与线上 `20261218-003244-f03c36` 运行状态）定位到以下 6 处真实缺口：

| 编号 | 现象 | 代码证据 | 根因 |
|---|---|---|---|
| G1 | 聊天中看不到滑块 | `web/energy-report.js:67` 使用 `sandbox=""` 禁用脚本；`web/index.html` 原引用不存在的 `travel-report.js` | 滑块仅在独立打开的完整报告页有效，聊天内无调音台 |
| G2 | 出行端未接入已保存权重 | `src/agent/decision/scorer.py:420`、`src/agent/travel/skills/catalog.py:284`、`route_handler.py:196` | 仅节能接入 `saved_preference_weights`，出行忽略了 `load_saved_weights(user_id, 'travel')` |
| G3 | 难度阶梯在出行及 BehaviorStore 处未接入真实打卡 | `travel/skills/catalog.py:408`、`harness.py:365`、`route_handler.py:331` 未传 `user_id`；`load_user_behavior_events` 未只读聚合 `BehaviorStore` | 仅节能读 `energy_completions`，出行端后验仍停在先验 `0.5`（恒为 `steady`） |
| G4 | 调音台未回显后端真实权重与软降权透明池 | `energy/presentation.py` 未输出 `weights`、`soft_penalized`、`comfort_preserved_count` | 滑块默认 25/25/25/25，未能直观呈现 `utility_v2` 软降权保留可行池机制 |
| G5 | 四大论文创新点与六大理论缺少聊天内统一透视与交互闭环 | `web/codex-stream.js` 仅在有 `if_then_plan` 时展示简短卡片，缺少信念账本、TTM 五阶段步进条、Beta-Bernoulli 后验仪表、聊天内一键打卡与 6 类障碍排障 | 后端已计算完整 `belief_projection` / `behavior_scaffold` / `travel_harness` / `exposure_decision_id`，但前端未完整可视化 |
| G6 | 续写/接续路径未调用消息增强钩子 | `web/index.html:3900/3935/3982` 未触发 `CodexStream.enhanceMessage` 与理论透视挂载 | 页面刷新接续完成后，理论面板与脚手架卡片缺失 |

## 2. 总体改造方案（遵循安全、隐私与诚实边界）

不放开 `energy-report.js` iframe 的脚本限制（保持零脚本隔离预览），而是通过同源、纯 DOM（`textContent` 零原始 `innerHTML`）组件与后端闭环接口实现：

### 2.1 后端决策与行为闭环补全
1. **双域偏好权重闭环（`utility_prefs.py` + `scorer.py` + `energy/planner.py` + `travel/skills/catalog.py` + `travel/route_handler.py`）**：
   - `GET/POST /api/utility-weights`（`auth_required=True`，按 `user_id + domain` 隔离，正数归一，支持重置）。
   - `score_travel_routes(..., weights=None)` 新增显式权重覆写参数；当本轮无更强作用域信念或单轮优先级覆盖时，`TravelPreferenceRankerSkill` 与 `RouteHandler` 读取 `load_saved_weights(user_id, 'travel')` 驱动 `utility_v2` 排序，并将实际权重写入 `tool_result["weights"]`。
   - `energy_presentation` 输出 `weights`（取自 `plan.scoring_summary['weights']`）、每条 `utility_rows` 的 `soft_penalized` 标记（标识经舒适软降权仍保留在可行池的行动）以及 `comfort_preserved_count`，并同步放行于 `travel/presentation.py` 白名单。
2. **真实打卡驱动 Beta-Bernoulli 能力阶梯（节能 + 出行双域打通）**：
   - `behavior_closure.load_user_behavior_events(user_id, behavior_key)` 聚合：
     - `energy_completions` 中用户确认记录（`full/partial → True`、`none → False`、`no_opportunity` 不计入失败），用于家庭节能类行为；
     - 只读读取 `BehaviorStore`（`behavior_events.db`）中同一 `owner + behavior_key` 的已确认 `outcome` 事件（绝不向 `BehaviorStore` 静默回写，严格保留其 B1 影子与显式同意合同），用于出行（`commute_transit`）及显式自报记录。
   - 在 `energy/handler.py`、`travel/skills/catalog.py`、`travel/harness.py`、`travel/route_handler.py` 全部传入 `user_id`；`TravelDeliveryPresenterSkill` 同步挂载 `pinfo["belief_projection"]`。
   - 保留开关 `GREEN_AGENT_ADAPTIVE_LADDER=0` 一键退回先验。
3. **聊天内实时交互闭环 API（`src/server/routers/utility_prefs.py`，均 `auth_required=True`）**：
   - `POST /api/behavior/quick-checkin`：接收用户主动点击的自报打卡（要求显式 `consent: true`、`behavior_key`、`level: full|partial|none|no_opportunity`、可选 `action_id`/`action_date`）。家庭节能写 `energy_completions`（`no_opportunity` 仅返回不计失败提示，不伪造成功/失败）；出行/通用自报经 `BehaviorStore.append` 记录显式 `outcome`（`no_opportunity` 不写入失败）。接口即时返回最新 `adaptive_difficulty`（`band`, `max_difficulty`, `posterior_mean`, `alpha`, `beta`, `eligible_successes`, `eligible_failures`, `reason`, `recovery_message`）。
   - `POST /api/behavior/barrier-rescue`：调用后端权威 `diagnose_barriers_and_adapt` + `compute_adaptive_difficulty` + `build_implementation_intention`，针对 6 类障碍（`comfort / family / forgot / time / cost / skepticism`）返回降幅替补微步、排障提示与更新后的 If-Then 弹性退路。

### 2.2 前端论文创新与理论全透视引擎
1. **升级 `web/utility-mixer.js`**：
   - 初始滑块自动对齐本轮后端真实 `weights`（并可加载已保存权重覆盖）。
   - **实时重排变化高亮条**：当拖动滑块导致首位推荐发生变化时，立即显示 `⚡ 首位已实时重排：原首位 → 新首位（效用分变化）`。
   - **舒适软降权透明池徽章**：对 `soft_penalized=true` 的行动标注 `舒适软降权 · 保留于可行池`，直观证明“不硬删可行方案”。
2. **新增 `web/theory-showcase.js`（论文核心理论实时运行态透视卡）**：
   - 挂载于助手消息（覆盖实时流式、断线续写与刷新接续），紧凑、可折叠、移动端零溢出：
     - **区块 ① 四元作用域信念账本（`F / B0 / C(σ) / W`）**：展示活跃事实、基线习惯、带作用域标签（永久/周期/临时/单次）的约束及已到期自动恢复的临时障碍。
     - **区块 ② `utility_v2` 效用决策与曝光账本**：展示排序模式、生效权重、候选池/排除/舒适保留数、`exposure_decision_id`。
     - **区块 ③ 知行鸿沟多理论闭环引擎**：
       - **TTM 五阶段可视化步进条**（`无意向 → 意向 → 准备 → 行动 → 维持`）+ 阶段专属功能支架解释 + **TPB 感知控制** + **ELM/SHIFT** 理论标签；
       - **Beta-Bernoulli 能力-难度阶梯仪表**（档位徽章 + $\hat{p}=\alpha/(\alpha+\beta)$ 进度条 + 可行动机会完成统计 + **一键自报打卡栏** `✓ 今日做到 / ◐ 做到一半 / 遇阻跳过(不扣分)`，点击实时刷新后验进度条与档位）；
       - **6 类障碍一键排障救援芯片**（点击调用 `/api/behavior/barrier-rescue` 并支持访客确定性本地兜底，即时呈现降幅微步与弹性退路）；
       - **Gollwitzer If-Then 执行意图卡 + `.ics` 日历导出**。
     - **区块 ④ Harness 稳定外壳 & 完整交互 HTML 报告入口**：出行展示 G1–G6 门禁状态与报告直达链接；节能展示来源门禁、完整报告链接或一键“生成完整家庭节能报告”按钮（严格遵守现有 `final_report=False` 合同）。
3. **完整 HTML 报告模板同步**：在 `travel_plan_report.html` 与 `energy_plan_report.html` 同步展示 Beta-Bernoulli 后验统计与 `adaptive_difficulty.reason`。

## 3. 范围

仅涉及本需求相关文件：
- 后端：`src/user_profile/utility_prefs.py`、`src/server/routers/utility_prefs.py`、`src/server/routers/__init__.py`、`src/agent/decision/scorer.py`、`src/agent/energy/{presentation.py, planner.py, handler.py, tracker.py}`、`src/agent/travel/{presentation.py, route_handler.py, harness.py, skills/catalog.py}`、`src/agent/behavior_closure.py`、`src/agent/templates/{travel_plan_report.html, energy_plan_report.html}`。
- 前端：`web/utility-mixer.js`、`web/theory-showcase.js`、`web/codex-stream.js`、`web/codex-ui.css`、`web/index.html`（缓存版本统一升至 `?v=20261218.1`）。
- 严格排除工作区无关未提交改动（`short_term.py`、`commands.py`、`sources.json`、`update_log.json` 等）；不动 `greenagent.top`、命名隧道、DNS、8001 端口与现有业务库数据。

## 4. 验证与验收标准

1. **Python 单元与接口测试**（`tests/test_chat_mixer_ladder_20261218.py` 扩展）：
   - 节能/出行双域权重保存、隔离、归一与 `score_travel_routes`/`EnergyPlanner` 生效验证；
   - `energy_completions` + `BehaviorStore` 只读聚合驱动 Beta-Bernoulli 阶梯在 `steady ↔ stretch / step_down` 间跃迁，`no_opportunity` 永不计失败；
   - `POST /api/behavior/quick-checkin` 与 `POST /api/behavior/barrier-rescue` 鉴权与实时返回验证；
   - `energy_presentation` 软降权与权重字段通过历史快照白名单验证。
2. **既有核心回归全量通过**：节能、出行 Harness、路线处理器、四支柱升级、企业级演化、聊天资产、技能市场全过（0 失败）。
3. **无头 Edge 端到端浏览器验证（1280px & 390px）**：
   - 在真实 `index.html` 聊天容器渲染节能与出行助手回复，验证：拖动滑块实时重排首位并弹出变化提示、保存偏好调用 `/api/utility-weights`、TTM 五阶段步进条与信念账本正确呈现、点击一键打卡实时更新 Beta-Bernoulli 后验进度条与档位跃迁、点击障碍芯片即时弹出降幅救援方案、0 控制台错误、0 横向溢出，并人工检查三张实景截图。
4. **受管发布与公网核验**：热备全部生产 SQLite 库并校验 `PRAGMA quick_check=ok`，冻结候选并校验全部非目标文件 SHA256 不变，上线 `https://greenagent.top` 后校验本机与公网新静态资源 SHA256 100% 匹配及所有新接口匿名 `401`。

## 5. 回退与局限

- **回退**：停止监督器 → 用 `.dev-run/chat-mixer-theory-20261218/release.json.prev-20261218-003244-f03c36` 恢复 `.public-run/release.json` → 重启监督器；`GREEN_AGENT_ADAPTIVE_LADDER=0` 可立即停用打卡接入。
- **诚实局限**：一键打卡与障碍救援属于用户自报行为证据与机制级闭环展示，不宣称已完成自然人长期对照实验或表计实测净减排；界面展示严格对应真实后端字段，不编造未观测画像或群组对比数据。

## 6. 热修补丁：完整节能报告快捷按钮选择器修复（2026-12-18 08:56）

- **问题依据**：用户点击聊天内「📄 生成完整交互式家庭节能报告」无响应。核查 `web/index.html:2516` 实际聊天输入框 ID 为 `#message-input`，而 `web/theory-showcase.js` 原写 `getElementById('user-input') || querySelector('textarea, input[type="text"]')` 误命中页面顶部隐藏输入框，导致 `#message-input` 为空、`sendMessage()` 直接返回。
- **范围与方案**：仅修改 `web/theory-showcase.js`（改为优先绑定 `#message-input` 并直接调用 `win.sendMessage('生成完整家庭节能报告')` 或点击 `.send-btn`，同时加点击反馈态）与 `web/index.html`（缓存版本升至 `theory-showcase.js?v=20261218.2`），并在 `tests/chat_mixer_theory_ui_20261218.cjs` 增加真实按钮点击断言。
- **验证与回退**：运行 Python 资产测试与无头 Edge 按钮点击断言后受管发布并双端核验 SHA256；回退同第 5 节。
