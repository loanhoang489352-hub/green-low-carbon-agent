# 低碳出行与个性化家庭节能 · 全生命周期重构与渐进式交互呈现设计

- 日期：2026-12-18
- 状态：**用户已明确批复「全选 A」（2026-12-18 20:47：`U1=A, U2=A, U3=A, U4=A`），进入按方案编码、隔离验收与受管上线实施阶段**
- 线上基线：`https://greenagent.top` · `release_id=20261218-091656-fea398` · `run_id=e9136b281f4c4d6b84502366fa196d94`
- 审计方式：四路并行专家只读深查（家庭节能全生命周期审计、低碳出行全生命周期审计、前端 DOM 栈与渐进披露架构设计、生产运行元数据与行为理论契合度核查），**零生产写入、零真实对话原文/PII 留存**。

---

## 一、核心问题定性：为什么当前回答杂乱、且动态调整/打卡面板过早弹出？

对 `2026-12-17 23:11 ~ 2026-12-18 15:12` 生产 `stream_runs.db`（63 条已脱敏结构化 Run）及 6 份 `.public-run/app-*.log` 的只读审计证实：**服务端本身 0 崩溃、0 HTTP 5xx、0 Python 异常**。用户感知到的“回答有问题、动态调整一开始就出来、结构混乱”，完全源于**生命周期门控缺失 + DOM 挂载乱序 + 多组件 4–5 倍内容重复**三大架构性缺陷：

### 1.1 线上脱敏实证（`data-prod/stream_runs.db`，2026-12-18）

| 线上典型场景 | 实际 Run 样本（已脱敏） | 后端真实状态 | 前端错误弹出的重型模块 |
|---|---|---|---|
| **家庭节能 · 首轮草稿** | Dec 18 全部 `8/8` 节能 Run（新调音台上线后 `5/5`：`#20,#22,#30,#33,#35`） | `energy_plan.status='draft'`，`final_report=False`，`html_report_url=None`（正文结尾仍在请用户先确认再出报告） | **① `energy-report.js` 将 420px 沙箱 iframe `prepend` 到正文最上方（劫持首屏 510px）**；② `UtilityMixer` 四维滑块立即弹出；③ `TheoryShowcase` **默认全展开（~820px）**，直接给出“今日做到”打卡与 6 类障碍救援；④ `CodexStream` `If-Then` 卡插在正文和执行轨迹中间 |
| **多日跨城出行 · 选景点中间轮** | `#03–#08`（连续 6 轮，`resp_len=31–52字`） | `choice_stage='stop'`，`report_allowed=False`，`legs_verified=0/4`，`strategies=0` | `TravelDeliveryPresenterSkill` 绕过 `report_ready()` **连续 6 轮把 20.5KB 空壳草稿 HTML 写盘**；`TravelBehaviorClosureSkill` 仍触发，在 31 字选景点提示下弹出含假文案（“出发地→目的地 / 已核验的公共交通方案”）的 `If-Then` 卡 + 默认展开的 `TheoryShowcase`（打卡/障碍救援/HTML 报告按钮） |
| **同城出行 · 缺定位/报错轮** | `#17, #25`（`resp_len=70字`） | `error_category='location_required'`，`routes=[]` | 无任何可用路线，仍弹出 `Harness 6/6` + 展开的 `TheoryShowcase`（打卡/障碍救援）+ `If-Then` 卡 |
| **多日跨城出行 · 最终确认轮** | `#02`（`resp_len=1043字`） | `report_allowed=True`，`legs_verified=4/4`，`strategies=2`，`html_report_url=True` | **反过来缺失 `UtilityMixer`**（`web/index.html:5177` 只认顶层 `toolResult.routes`，不认 `itinerary.strategies`） |
| **同城出行 · 首次比价轮** | `#15,#16,#18,#19,#23,#24` | 返回 8 条候选，用户尚未确认采用哪条 | 立即弹出 `UtilityMixer` + 展开 `TheoryShowcase`（含“今日做到”打卡）+ `If-Then` 卡 + 重复两份 HTML 报告按钮 |

*(注：生产日志同时再次观察到已知的 OpenRouter Jev `HTTP 403` 问题——当前日志 13 次、每次白等 `1.01–4.37s` 后回退本地路由；该项按 `AGENTS.md` 仍保留在 `docs/design/jev-deep-optimization-20261218.md` 的 J1–J4 待用户单独拍板，不在本设计中静默修改。)*

### 1.2 精准源码级缺陷清单（12 项根因）

1. **420px 沙箱 iframe 强行顶在正文之前**（`web/energy-report.js:118`）：`host.prepend(section)` 把“报告预览”塞在 `.answer-body` 上方，导致用户先看到 510px 重复预览框才看到助手第一句话，且与下方正文“确认后再制作最终报告”自相矛盾。
2. **反馈栏选择器写错，导致滑块与理论面板悬吊在点赞/时间栏下方**（`web/utility-mixer.js:335`、`web/theory-showcase.js:615`）：两处均查询不存在的 `.feedback-actions, .feedback-bar`（实际类名为 `.message-feedback`，见 `web/index.html:5074`），100% 退化为 `host.appendChild(...)`，把约 1,300px 的交互面板挂在复制/点赞/时间戳下方。
3. **`If-Then` 卡楔入正文与执行轨迹之间**（`web/codex-stream.js:557-558` vs `web/index.html:4365`）：两者都调用 `answerBody.insertAdjacentElement('afterend', ...)`，后执行的 `CodexStream` 把 `.codex-intent-card` 硬塞在 `.answer-body` 与 `.trace-panel` / 地图 / 选景点按钮之间。
4. **单条助手消息 4–5 倍内容重复，首屏高达 2,500–3,000px**：
   - 家庭节能同一份 Top-3 行动在 `.energy-report` iframe、`.answer-body`、`.recommendations`、`.energy-card`、`.umx` 重复 **5 次**；偏好切换入口重复 **3 次**；HTML 报告链接重复 **4 次**。
   - 低碳出行同一组路线在 `_render_routes` 正文、`.travel-card`、`.umx` 重复 **3 次**，且 `.umx` 拖动重排后**不联动高德地图和 `.travel-card`**。
   - `codex-stream.js` 与 `theory-showcase.js` 重复展示 `TTM 阶段`、`能力阶梯`、`调整理由`、`HTML 报告链接`，却把 `.ics` 导出和“容易忘记”救援拆在相隔 1,500px 的两张卡里。
5. **前后端均无显式阶段状态机，且 `TheoryShowcase` 默认强行全展开**：
   - `web/theory-showcase.js:209` 硬编码 `expanded = bctx.domain === 'energy' || bctx.domain === 'travel' || Boolean(execPlan)`，任何回合都占满 ~820px。
   - `src/agent/travel/skills/catalog.py:396-397` 中 `TravelBehaviorClosureSkill.can_run()` 只检查 `ctx.response is not None`，连缺定位报错和选景点中间轮都强行产出脚手架。
   - `src/agent/energy/handler.py:301-303` 在缺前置条件阻塞追问时仍挂载 `constraint_application`，触发 `theory-showcase.js:159` 在追问气泡里挂出障碍救援卡；`core.py:1360-1362` 还会把缺项问题在气泡里拼两次。
6. **出行草稿误生成 HTML 报告 + 假门禁印章（诚信红线 Bug）**：
   - `src/agent/travel/skills/catalog.py:477` 在 `core.py:1475` 计算 `report_ready()` 之前、且在 `harness.py:517` 运行 `TravelHarnessVerifier` 之前就写盘生成 HTML。
   - `src/agent/travel_reporter.py:117-129` 读取与 `harness.py` **完全不匹配的门禁键名**（`G1_weather_safety` vs `G1_evidence_integrity`）且默认 `True`（`bool(h_gates.get(gid, True))`），导致未经核验的草稿报告被盖上虚假的 `6/6 门禁全过` 印章。
7. **家庭节能信念持久化顺序 Bug（静默丢失）**：
   - `src/agent/energy/handler.py:154` 判断 `if work.can_save and ext.beliefs:` 时，`work.can_save` 仍为默认值 `False`，真正的 `work.can_save = work.delegation_level != 3` 到第 178 行才赋值，导致节能对话中抽取的四元信念从未落盘。
8. **家庭节能生命周期闭环断裂**：
   - `energy/handler.py:462` 即使 `final_report=True` 仍硬编码 `status='draft'`；聊天打卡接口 `utility_prefs.py:78` 只能写入孤儿 `plan_id="chat-checkin"`；而补数问卷结束/跳过（`core.py:2651, 2739`）又直接跳过草稿确认强塞 `final_report=True`；`core.py:1356` 确认正则过窄（说“确认方案/就按这个来”无法触发确认）。
9. **出行正文与卡片不同步 + 结论被折叠隐藏**：
   - `RouteHandler.finalize`（`route_handler.py:328`）在 `TravelPreferenceRankerSkill`（`catalog.py:298-337`）改写 `data["recommended"]` **之前**就生成了正文，导致正文推荐与卡片高亮可能打架。
   - `route_handler.py:463-501` 在主推荐之前堆叠 `[碳:0.95 费:0.8 时:0.7 天:1.0]` 内部调试分与多行公式展开，字数超过 1400 字符触发 `organizeAnswer()`（`web/index.html:5292`），**把 `🌟 推荐` 结论和天气折叠藏进了“展开完整回答”**。
   - 多日行程最终回复（`travel/handler.py:985-988`）把斜体免责注脚写在回答正中间，并在已选定酒店后仍打印 `**住宿候选**`（`919-924`）。
10. **跨领域文案串台 & 导航写死公交**：
    - `web/theory-showcase.js:30, 34` 把节能的“温度/淋浴类动作、设备更换”文案写死进出行障碍救援按钮。
    - `web/index.html:4870-4871` 的 `openAMapNav` 硬编码 `&mode=bus`，即使用户点了骑行/步行/自驾仍拉起公交导航。
    - `src/server/routers/utility_prefs.py:137` 错误提示列出旧版障碍键名（`time/cost/skepticism`）。
11. **历史回放与流式续接失真**：
    - `web/index.html:4684-4712` 回放历史会话只调 `addMessage`，不恢复 Studio 状态；`3900-3909 / 3992-4001` 流式续接若已有流出文本会跳过卡片与 Studio 挂载。
12. **违背论文核心行为理论契约（学术对齐缺陷）**：
    - **TTM 阶段-功能错配**：在用户尚未选定方案的“权衡/澄清”轮强推“行动期”的打卡与排障救援，重演论文第五章批判的阶段塌缩问题。
    - **Gollwitzer 卢比孔模型违背**：执行意图（If-Then）必须建立在用户形成明确**目标意图（Goal Intention，即拍板采用某方案）**之后；对未定草稿或空占位符绑定 `.ics` 提醒会削弱心理承诺。
    - **ELM 认知负荷过载**：在 31–70 字的选点/澄清轮塞入 800–1,300px 的理论与调参壁垒，挤占工作记忆，削弱最终方案到达时的中心路径精细加工。
    - **`utility_v2` 认识论前提**：四维效用重排与舒适软降权透明池，仅在硬约束（$F, B_0, C(\sigma)$）筛出完整、已核验的可行候选集后才成立。

---

## 二、总体架构重塑：五槽位确定性版式 + 生命周期门控 + 统一决策工作室

借鉴 Codex / Antigravity 的克制编辑流哲学（**正文优先、一轮一焦点、深度能力按需展开、零卡片套卡片**），将两项旗舰功能统一纳入同一套前后端架构契约：

### 2.1 前端统一五槽位 DOM 契约（彻底终结 `prepend` / `afterend` / 错位反馈栏）

所有助手消息的 `.message-content` 固定为以下 5 个语义槽位，由单一编排器 `MessagePresenter.mount(messageEl, payload)` 按阶段挂载（实时发送、断线续接、历史回放三路合一）：

```text
.message.assistant > .message-content
 ├── [Slot 1] .msg-slot-meta       ← 极简行内状态条：[📍 城市·定位源] [⚡ 思考与执行过程 ▾ (默认折叠)]
 ├── [Slot 2] .answer-body         ← AI 正文永远排第一（首屏 0px 劫持，结论前置，单屏可读）
 ├── [Slot 3] .msg-slot-primary    ← 至多 1 张核心任务卡（补数表单 / 选点选酒店器 / 地图+路线卡 / 家庭节能决策卡）
 ├── [Slot 4] .msg-slot-studio     ← 【仅在方案就绪/确认后出现】统一决策与行为工作室（默认折叠为 44px 胶囊停靠栏！）
 └── [Slot 5] .msg-slot-footer     ← 永远垫底：[参考依据折叠] → [.suggestions 下一步胶囊] → [.message-feedback 永远在最底]
```

**量化收益预估：**
- `.answer-body` 上方劫持高度：**510px → 24px（-95%）**
- 家庭节能单轮默认高度：**~2,960px → ~810px（-73%）**
- 低碳出行路线轮默认高度：**~2,550px → ~1,050px（-59%）**；选点/澄清轮：**~1,550px → ~480px（-69%）**
- 重复行动/路线列表：**4–5 份 → 1 份**；重复 HTML 报告入口：**4 个 → 1 个**；`.message-feedback` **100% 锁定最底部**。

### 2.2 统一决策与行为工作室（`.ga-studio`，位于 Slot 4）

将原先割裂且重复的 `.codex-intent-card` + `.umx` + `.thx-card` + `.energy-report` 预览栏，整合为**一个沿用 `--cx-*` 视觉令牌的克制工作室组件**：

- **默认态：单行 44px 交互胶囊停靠栏（Collapsed Pill Dock）**
  ```text
  ┌──────────────────────────────────────────────────────────────────────────────────┐
  │ ✦ 方案微调与行动闭环  [🎛 偏好调音台] [🎯 If-Then·打卡·排障] [🛡 信念与门禁] [🧭 规划×反思]  [展开 ▾] │
  └──────────────────────────────────────────────────────────────────────────────────┘
  ```
  *设计要点*：用自然产品语言替代工程黑话（默认不再写“论文创新与理论引擎 · 实时运行态”，改用“方案微调与行动闭环”，同时在胶囊与标签页内清晰呈现 `utility_v2`、四元账本、TTM、Beta-Bernoulli、Harness 门禁、Plan×ReAct×Reflexion 全部学术机制，方便演示与答辩一键直达）。
- **展开态：4 个聚焦标签页（点击任意胶囊直达对应 Tab，再次点击即收起）**：
  1. **Tab 1 · `🎛 偏好调音台`（`utility_v2` 实时重排 + 舒适软降权透明池）**
     - 公式胶囊 `S(a|W) = ∑ wⱼ·x̃ⱼ(a)` + 5 预设 + 4 滑块 + 首位切换高亮横幅 + `保存为我的偏好`（`POST /api/utility-weights`）+ `恢复均衡`。
     - **核心联动升级**：拖动滑块时**原地重排并高亮 Slot 3 的主卡片**——家庭节能原地重排行动列表，**低碳出行原地重排路线卡片并同步调用 `selectTravelRoute` 实时切换高德地图焦点路线**，彻底消除第二份重复列表！
  2. **Tab 2 · `🎯 行动落地与排障`（TTM 五阶段 + If-Then + `.ics` + Beta-Bernoulli 打卡 + 6 类分域障碍救援）**
     - 合并原 `.codex-intent-card` 与 `TheoryShowcase` 模块 ②③④：TTM 5 阶段步进条 + Gollwitzer `如果—那么—遇阻退路` 卡片 + **`📅 导出日历提醒 (.ics)`** + Beta-Bernoulli 后验进度条与一键打卡（绑定真实 `plan_id`）+ **分域 6 类障碍救援**（节能显示“影响舒适/家人顾虑/容易忘记/临时受限/设备不支持/本来就在做”；出行显示“突发恶劣天气/赶时间/身体疲惫或带重物/临时路线受限/无共享单车或站点/本来就低碳出行”，严禁文案串台！）。
  3. **Tab 3 · `🛡 信念账本与核验门禁`（$F / B_0 / C(\sigma) / W$ + 到期恢复 + 真实 Harness G1–G6 / 来源防幻觉）**
     - 清晰 2×2 展示四元作用域账本、可行池过滤比、`exposure_decision_id`，以及真实执行后的 Harness 门禁（修复 `travel_reporter.py` 键名不一致问题，未跑完绝不盖假绿章）。
  4. **Tab 4 · `🧭 全局规划与反思进化`（Plan-and-Execute × ReAct × Reflexion）**
     - 当存在 `execution_plan` 或 `reflexion` 时显示步骤勾选清单、`↻ 动态改道` 与跨回合反思库统计。
- **底部唯一报告条（1 条不重复）**：
  - 唯一权威入口 `📊 打开完整交互式 HTML 报告 ↗`（仅在最终确认且通过门禁时展示），家庭节能附带轻量 `[📄 摘要弹窗]`（按需打开原 `EnergyReport` 零脚本沙箱 `<dialog>`）与 `[↓ 离线 HTML]`。

---

## 三、旗舰功能一：个性化家庭节能 · 四阶段生命周期设计

在后端 `EnergyOptions`、`EnergyHandler`、`energy_presentation()`（`tool_result.energy.plan_stage`）及 `personalization_info.plan_stage` 引入显式状态机，并加入 `src/agent/travel/presentation.py:_FIELDS` 白名单以保证历史回放一致：

```mermaid
flowchart LR
    S1["Stage 1: intake<br/>缺前置信息/补数中"] --> S2["Stage 2: draft<br/>初版方案审阅与取舍"]
    S2 -->|补充精算参数| S1
    S2 -->|点击「确认采纳并生成报告」<br/>或回复「确认方案/就按这个」| S3["Stage 3: confirmed<br/>方案锁定·激活计划·解锁工作室与HTML报告"]
    S3 -->|后续打卡 / 反馈执行障碍| S4["Stage 4: post_action<br/>行动打卡·能力阶梯自适应·障碍闭环降幅"]
    S4 -->|重新调整偏好/重排| S3
```

### 各阶段精准呈现与后端契约

| 阶段 (`plan_stage`) | 触发条件 & 数据库状态 | `.answer-body` 正文写法 | 展示的交互组件（严格顺序） | 明确禁止弹出 |
|---|---|---|---|---|
| **Stage 1: `intake`**（资料采集） | 缺 `family_size` / `appliances` 阻塞项，或用户主动进入“补充精算信息”。DB：无激活方案。 | 一句话列出已知事实 + 单次清晰追问（支持一句话补多项，修复 `core.py:1362` 重复追问 Bug）。 | Slot 1 折叠轨迹 → Slot 2 追问正文 → Slot 5 快捷示例/“跳过先看建议”胶囊 → 反馈栏 | **全部节能卡、420px iframe、调音台、If-Then、打卡、6 类障碍救援、`TheoryShowcase`** |
| **Stage 2: `draft`**（初版方案审阅） | 首轮满足前置条件，**或完成 `intake` 后先进入草稿审阅（修复 `core.py:2651,2739` 跳过草稿直接出最终报告 Bug）**，或用户调整侧重点。DB：`status='draft'`。 | **极简结论优先（<800 字，不触发 `organizeAnswer` 折叠）**：1 行已确认家庭依据 → 1 行电费碳排情景（如有账单）→ 精炼 Top-3 行动与节省区间 → 1 行诚实口径说明 → 1 行清晰引导：“满意请点击下方「确认方案并生成完整报告」，也可先切换侧重点或补充精算参数。” | Slot 1 轨迹 → Slot 2 精炼正文 → **Slot 3 统一节能初版卡**（`主推/少折腾/省钱/减碳` 4 标签 + 每项 `依据与来源` 折叠 + 底部主按钮 `[✓ 确认此方案并生成完整报告]` & 次按钮 `[补充精算参数]`）→ Slot 5 阶段化建议 → 反馈栏 | **420px 顶置 iframe**、**`.umx` 动态调音台（待确认后再释放，见 U1）**、**打卡按钮**、**6 类障碍救援**、**If-Then 卡**、**重复 `.recommendations` 折叠栏** |
| **Stage 3: `confirmed`**（方案确认 & 完整交付） | 点击 `[✓ 确认此方案并生成完整报告]`（结构化 `plan_action: energy_confirm`）或自然语言确认（`确认方案/就按这个/开始执行/生成完整家庭节能报告`）。DB：**将 `household_plans.status` 正式切为 `'active'` 并绑定真实 `plan_id`**，渲染完整独立 HTML 报告。 | 简洁确认交付：已为你锁定并激活本轮家庭节能方案（附核心 3 项承诺与唯一完整交互 HTML 报告入口；不再输出过时的“补充精算信息”废话）。 | Slot 1 轨迹 → Slot 2 确认正文 → **Slot 3 统一节能已确认卡**（带 `utility_v2` 贡献微条、`舒适软降权` 徽章，与调音台原地联动）→ **Slot 4 统一工作室（默认折叠 44px 停靠栏，含完整 4 Tab：偏好调音台 + 行动闭环/If-Then/`.ics`/绑定真实 `plan_id` 的打卡/6 类节能障碍救援 + 四元信念与防幻觉门禁 + 唯一完整 HTML 报告 & 沙箱弹窗/下载）** → Slot 5 下一步胶囊（`记录今日执行打卡`/`遇到障碍微调`）→ 反馈栏 | 顶置 420px iframe、重复 `.energy-card`、重复 `.recommendations`、4 份重复报告链接 |
| **Stage 4: `post_action`**（执行后打卡与排障） | 确认后的后续回合：用户点击打卡、反馈阻力（太麻烦/怕热/家人不同意/忘了/临时受限）或汇报执行情况。DB：写入真实 `energy_completions` / `ScopedBeliefStore`。 | 行为教练式聚焦回复：确认打卡或障碍归因（事实 $F$ vs 临时 $C(\sigma)$ vs 舒适软降权），给出更新后的 Beta-Bernoulli 能力阶梯与降幅微步替补。 | Slot 1 轨迹 → Slot 2 教练回复 → **Slot 4 工作室自动聚焦打开 Tab 2（行动闭环：刷新后的能力阶梯进度条 + 打卡 + 障碍救援 + 更新后的 If-Then）** → Slot 5 建议 → 反馈栏 | 整套 4 标签方案卡、报告预览 iframe、资料补数提示 |

**同步修复的家庭节能底层缺陷：**
- 修复 `src/agent/energy/handler.py:154` vs `178` 顺序 Bug：先算 `delegation_level` 与 `can_save`，再持久化 `ScopedBeliefStore` 信念。
- 修复 `handler.py:462`：`confirmed` 阶段写入 `status='active'`，打卡 API 关联真实 `plan_id`。
- 修复 `utility_prefs.py:137` 过时错误文案。

---

## 四、旗舰功能二：绿色低碳出行 · 三阶段生命周期设计

统一同城单程路线（`route`）与跨城多日行程（`itinerary`）的后端状态机，在 `tool_result["travel_stage"]` 和 `personalization_info["travel_stage"]` 同步输出 `travel_stage: "intake" | "choosing" | "confirmed"`（并写入 `travel/presentation.py:_FIELDS` 白名单）：

```mermaid
flowchart LR
    T1["Stage 1: intake<br/>澄清起终点/天数/日期/风格<br/>或定位报错恢复"] --> T2["Stage 2: choosing<br/>同城：多方案地图比选待拍板<br/>跨城：逐站选景点 → 选住宿"]
    T2 -->|同城点击「确认按此方案出发」<br/>或跨城完成末站+酒店选择| T3["Stage 3: confirmed<br/>最终行程/路线确认<br/>解锁工作室·调音台·行动闭环·HTML报告"]
    T3 -->|微调权重 / 换第N天 / 遇到障碍| T3
```

### 各阶段精准呈现与后端契约

| 阶段 (`travel_stage`) | 同城单程 (`route`) | 跨城多日 (`itinerary`) | 展示组件（严格顺序） | 明确禁止弹出 |
|---|---|---|---|---|
| **Stage 1: `intake`** | 意图澄清、缺起终点、家庭地址未填、或 `location_required` / provider 失败（`routes=[]`） | 追问天数/日期/出发地/住宿/旅行风格，或 `places_requested == 0` | Slot 1 轨迹 → Slot 2 单问澄清/错误恢复正文 → Slot 3 行内轻量表单/风格选择器 → Slot 5 `跳过直接给方案` → 反馈栏 | **`TravelBehaviorClosureSkill` 跳过**、**无 `If-Then`、无 `UtilityMixer`、无 `TheoryShowcase`、无 HTML 报告** |
| **Stage 2: `choosing`** | 返回已核验多路线（`routes.length >= 1`），用户尚未点击确认或选定方式 | `choice_stage in ('stop', 'hotel')` 或存在待确认景点/待选酒店 | **同城**：Slot 1 轨迹 → **Slot 2 结论前置精炼正文**（首行即 `🌟 推荐 XX：28分钟 · ¥4 · 比自驾少排 2.1kg` + 1 行天气；彻底去掉 `[碳:.. 费:..]` 调试串和公式墙，避免被 `organizeAnswer` 折叠）→ **Slot 3 交互地图 + 路线对比卡**（按当前聚焦模式修正 `openAMapNav` 的 `mode=bus/ride/walk/car`；卡片底部增加清晰主按钮 **`✓ 确认按此方案出发`**）→ Slot 5 决策胶囊（`就按推荐出发`/`改按省时优先`/`今天不想骑行`）→ 反馈栏。<br>**跨城**：Slot 1 轨迹 → Slot 2 极简 2 行选点/选酒店提示 → **Slot 3 景点/酒店候选选择器** → 反馈栏。 | **`TravelBehaviorClosureSkill` 跳过**（G6 仅在 `confirmed` 验收）、**无草稿 HTML 写盘**（`report_ready()` 前置门禁）、**无打卡与障碍救援**、**无展开的 `TheoryShowcase`**、**无跨城未定轮调音台** |
| **Stage 3: `confirmed`** | 用户点击 `.travel-card` 上的 **`✓ 确认按此方案出发`**（新增 `plan_action: travel_route_confirm` 写回任务并记入 `ExposureChoiceLedger`）或自然语言确认（“就选地铁/按推荐出发”） | 景点与住宿全部选定、`_public_plan_final=True` 且 `report_ready()` 通过 | **同城**：Slot 1 轨迹 → Slot 2 确认出发摘要（关键换乘/天气提醒/碳边界 1 行注脚）→ **Slot 3 已确认路线卡 + 聚焦地图 + 模式匹配高德导航** → **Slot 4 统一工作室（44px 折叠停靠栏）**：<br>· Tab 1 `🎛 偏好调音台`（四维滑块 **实时重排路线卡并联动地图焦点**，遵循本轮权重不静默覆写）<br>· Tab 2 `🎯 出行行动闭环`（绑定真实起终点与已选方式的 If-Then + `.ics` + 出行打卡 + **出行专属 6 类障碍救援**）<br>· Tab 3 `🛡 四元账本与真实 Harness G1–G6`<br>· 唯一 **`📊 打开完整交互式出行 HTML 报告 ↗`**（仅在 `not is_private_gps` 且 `Verifier` 通过后生成）<br>**跨城**：Slot 1 轨迹 → Slot 2 有序最终行程摘要（修复中段免责声明错位 & 已选酒店后去掉 `**住宿候选**` 标题）→ **Slot 3 逐日地图与换乘卡** → **Slot 4 统一工作室**（**补齐跨城多组合 `strategies` 的 `UtilityMixer`** + 出行闭环 + 真实 Harness 门禁 + 唯一完整多日 HTML 报告）→ Slot 5 → 反馈栏 | 重复路线文本墙、重复 HTML 报告按钮、未核验假 6/6 印章、能源类障碍文案 |

**同步修复的低碳出行底层缺陷：**
1. **重排先于正文渲染**：将 `TravelPreferenceRankerSkill` 结果回写或延迟正文组装到排序核验之后，彻底消除“正文推荐 A、卡片高亮 B”的分裂。
2. **调整 Harness 管线顺序**：`Verify → Repair` 移到 `TravelHTMLReporter` **之前**，把真实 `HarnessReport.gates` 传入报告器并统一 `G1..G6` 键名（缺失默认 `False` 而非 `True`），杜绝假绿章。
3. **补齐 `report_ready()` 前置拦截**：在 `TravelDeliveryPresenterSkill` 内执行与 `turn_runtime.report_ready()` 一致的门禁，绝不在 `choice_stage='stop'/'hotel'` 写盘生成草稿 HTML。
4. **修复 `openAMapNav` 模式映射**：按当前聚焦 `.travel-route.focused[data-mode]` 动态映射 `bus / ride / walk / car`。
5. **修复“生成出行报告”续问丢字段**：`core.py:496-582` 补齐 `personalization_info` 中已确认行程的 `html_report_url` 与阶段标记。

---

## 五、需要用户拍板的 4 个关键设计取舍（U1–U4）

按项目协作规范，以下 4 项涉及核心交互节奏与呈现取舍，列出推荐方案与备选，请用户明确回复确认或调整：

| 编号 | 设计议题 | 推荐方案（A · 推荐） | 备选方案（B） | 影响说明 |
|---|---|---|---|---|
| **U1** | **同城单程点到点路线（如“从 A 到 B 怎么走”）：动态调音台与行动闭环何时出现？** | **严格两步确认（A）**：首次返回路线为 `choosing` 阶段，只展示「精炼结论 + 交互地图 + 路线对比 + 主按钮 `✓ 确认按此方案出发`」；点击确认或回复“就选地铁”进入 `confirmed` 后，再在下方出现折叠的「决策工作室（调音台/If-Then/打卡/报告）」。 | **单程一步到位但折叠（B）**：同城点到点首次查出多条核验路线即视为方案就绪，直接展示「精炼结论 + 地图路线卡 + 底部默认折叠的 44px 工作室停靠栏」（用户不点开零干扰；多日行程与家庭节能仍严格等确认后才出现）。 | 方案 A 与家庭节能、多日行程完全一致，零早泄、最贴合卢比孔模型；方案 B 少点 1 次按钮，更适合高频查单程路线的即时微调。 |
| **U2** | **家庭节能 `draft`（初版审阅）阶段：是否允许在确认前调权重，还是确认后才给滑块？** | **确认后再出滑块（A）**：`draft` 阶段只保留简洁 4 标签对比（`主推/少折腾/省钱/减碳`）+ `[✓ 确认并生成完整报告]` / `[补充精算参数]`；点击确认进入 `confirmed` 后，在底部统一工作室解锁 `UtilityMixer` 4 维滑块微调与保存、If-Then/打卡/排障与完整 HTML 报告。 | **草稿阶段仅放精简“调权重”抽屉（B）**：`draft` 阶段允许点开 1 行折叠抽屉微调 4 维权重（但严格隐藏打卡、6 类障碍救援、If-Then 和 420px 预览框），确认后解锁行动闭环与完整报告。 | 方案 A 彻底响应“动态调整在最后确定方案后给出”，界面最干净；方案 B 适合先精细调权重再锁报告的用户。 |
| **U3** | **家庭节能顶置 420px 沙箱预览 iframe（`web/energy-report.js`）如何处理？** | **取消内嵌顶置 iframe，改为按需弹窗（A）**：完全移除聊天流里自动展开的 420px 嵌套滚动 iframe；保留其零脚本 CSP 沙箱构建引擎，收拢为确认态底部栏的 `[📄 摘要弹窗]` + `[↓ 离线 HTML]` + `[📊 打开完整交互报告]`。 | **移到底部折叠区（B）**：不再 `prepend` 到正文上方，改为仅在 `confirmed` 阶段放入底部折叠 `<details>` 内。 | 方案 A 直接减少 510px 冗余高度和双层滚动条卡顿，体验最接近 Codex / Antigravity。 |
| **U4** | **工作室（`.ga-studio`）在最终确认态（`confirmed`）的默认展开状态？** | **默认折叠为 44px 交互胶囊停靠栏（A）**：最终确认态在卡片下方呈现一行带实时状态徽章的胶囊栏（`🎛 偏好调音台` / `🎯 If-Then·打卡` / `🛡 账本·6/6门禁` / `📊 完整 HTML 报告`），点任一胶囊 1 秒展开对应标签页。 | **默认展开第一个核心 Tab（B）**：确认态自动展开 1 个精选标签页（~280px，其余收在 Tab 栏），让评委/用户零点击直接看见滑块与理论面板。 | 方案 A 最克制、手机端极友好；方案 B 更适合答辩录屏一屏展示滑块与闭环（且只在最终确认轮展开，前期轮次 0 干扰）。 |

---

## 六、验证与回退计划（批准后执行）

1. **后端隔离单测与回归**：
   - 新增 `tests/test_travel_energy_staged_lifecycle_20261218.py`：覆盖节能 4 阶段（`intake`/`draft`/`confirmed`/`post_action`）、`handler.py` 信念落盘顺序修复、活跃计划 `plan_id` 绑定、出行 3 阶段（`intake`/`choosing`/`confirmed`）、多日选景点/选酒店 0 草稿 HTML 写盘、`location_required` 0 脚手架泄露、`travel_reporter.py` 真实门禁键对齐与失败不盖绿章、路线排序与正文一致性。
   - 全量回归：`test_energy_handler_loop12.py`、`test_route_handler_loop13.py`、`test_travel_multiskill_harness_20261217.py`、`test_chat_experience_asset.py`、`test_utility_mixer_and_ladder_20261218.py`、`test_cognitive_engine_20261218.py`。
2. **无头 Edge 端到端与视觉截图验收（1280×860 桌面 + 390×844 手机）**：
   - 逐阶段验证并留存人工核验截图：
     - 节能 `intake` → `draft`（确认 0 顶置 iframe、0 滑块、0 打卡、0 障碍救援）→ `confirmed`（5 槽位顺序正确、`.message-feedback` 严格垫底、滑块原地重排、1 份报告入口）。
     - 出行 `intake`/`location_required` → `choosing`（选景点/选酒店/单程比价，0 早泄）→ `confirmed`（滑块联动高德地图切焦点、出行专属障碍文案、跨城策略调音台、唯一 HTML 报告入口）。
   - 历史回放与流式续接一致性测试；0 console/page error，0 横向溢出。
3. **受管发布与回退**：
   - 严格沿用现有受管发布脚本，对全部生产 SQLite 库做热备与 `PRAGMA quick_check=ok`，限定目标文件叠加，保留 4 处无关未提交工作区改动（`short_term.py`、`commands.py`、`sources.json`、`update_log.json`）、`greenagent.top`、命名隧道、DNS、端口 `8001` 与 `data-prod`。
   - 任何公网 SHA / ready / 端到端核验异常立即回滚至 `release_id=20261218-091656-fea398`。
