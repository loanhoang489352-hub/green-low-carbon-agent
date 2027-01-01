# 第一性原理 100× 体验与人因工程学全面升级方案（Wave 8–10，2026-12-27）

- **状态**：待用户审阅拍板（严格遵循「先文档、后操作」，审批前不修改任何业务代码）
- **当前线上基线**：`20261226-121921-bc7489`（Wave 1–7 已上线，RAG `42.67s → 126ms`、Neo4j `2,965ms → 43ms`、节能确认 `1.12s`、双领域托管 HTML 报告双向同源闭环）
- **核心目标**：在不增加任何 API/硬件预算、不牺牲安全/碳核算硬守卫与可维护性的前提下，基于**最新生产真实对话（截至 2026-12-26 21:06）**与**人因工程学（Human Factors / Cognitive Ergonomics）**系统审计，制定 Wave 8–10 的下一代 10×–100× 体验与 RSI 进化蓝图，同时为后续硕士论文（RQ1–RQ3）沉淀最高质量的可复核技术证据。

---

## 1. 正规完整 AI Agent 产品公司全员架构（8 大事业部 · 22 核心岗位 · G0–G6 发布门禁）

针对此前公司建制过于简陋的问题，本次正式建立完整工业级 AI Agent 产品公司组织与门禁体系：

| 事业部 | 核心岗位 | 职责与交付门禁 |
|---|---|---|
| **1. 高管与战略委员会（C-Suite）** | CEO（总负责人）、CTO（系统与架构总师）、CPO（产品与体验总师） | 把关第一性原理、ROI 排序、零增预算红线与论文 RQ 对齐（G0 战略立项） |
| **2. 人因工程与交互设计部（Human Factors & Design）** | VP of Human Factors（认知工效学）、Staff A2UI/Generative UI Architect、Design Systems & Accessibility Lead（WCAG 2.1 AA） | 认知负荷（Sweller CLT）、Hick-Hyman 决策复杂度、Fitts 触控工效、Norman 双鸿沟、Nielsen 0.1/1/10s 延迟感知审计（G1 人因门禁） |
| **3. Agent 核心与编排工程部（Core Harness & Loop）** | Principal Harness Architect、Loop & Routing Engineer、Streaming Protocol Engineer（AG-UI/SSE/Long-Poll） | 确定性快路径门禁、渐进式 Card-Before-LLM 流式协议、并行取证与并发隔离（G2 架构门禁） |
| **4. 领域产品研发部（Domain Engineering）** | Travel Orchestration Lead、Household Energy Lead、HTML Sandbox & Report Engineer | 低碳出行 1-Shot 批量行程画布、家庭节能确定性规划与双领域双向报告（G3 领域契约门禁） |
| **5. 记忆、知识与个性化算法部（Memory, KG & RSI Lab）** | VP of Personalization & RSI、Online Preference Learning Scientist（Plackett-Luce / Contextual Bandits）、Knowledge & Retrieval Engineer（RAG / Neo4j / Wiki） | 跨领域在线偏好学习、上下文 Thompson Sampling 干预框架、失败轨迹聚类与反事实回放晋升（G4 科学边界与消融门禁） |
| **6. 数据取证与评测工程部（Data Forensics & Eval）** | VP of Data Forensics、Offline Replay Benchmark Engineer、Telemetry & Pareto Analyst | `data-prod` 只读脱敏遥测、40+ 轨迹回放基准、Latency/Token Pareto 前沿（G5 可复现证据门禁） |
| **7. 质量保障、安全与站点可靠性部（QA, Sec & SRE）** | QA Automation Lead（Pytest + Playwright）、Computer-Use Live Tester（真机 Chrome）、Release & Rollback SRE、Privacy/Security Officer | 全量隔离测试、受管发布与 25 库热备、`https://greenagent.top` 20 项探针 + 真实浏览器 0 报错验收（G6 上线与回退门禁） |
| **8. 学术合规与留痕办公室（Research PMO）** | Scientific Honesty Auditor | 严守 4 级证据标签（`OFFLINE_SIM` / `REAL_SERVICE_TECH` / `NATURAL_USER_HCI` / `MEASURED_CARBON`）、脱敏留痕、不混同技术通过与自然人减排 |

---

## 2. 最新真实生产对话取证（`data-prod`, 截至 `2026-12-26 21:06`, 严格脱敏）

拉取最新 30 轮真实生产对话与 `exposure_ledger.db`（只读脱敏）发现 4 个极其尖锐的真实痛点：

1. **最新真实出行会话 `c=e97485`（`21:01:52 → 21:06:00`）暴露严重多轮摩擦**：
   - 用户为完成一次 1 日游行程，被迫经历 **6 轮交互、耗时 4 分 08 秒墙钟时间（35s 纯等待）**：
     - Turn 1（`6.23s`）→ 追问日期/出发地；Turn 2（`0.90s`）→ 追问出发地；Turn 3（`17.43s`）→ 才生成候选景点；
     - Turn 4（`2.05s`）点选第 1 站 → 仅回 71 字“还需选 2 站”；Turn 5（`1.76s`）点选第 2 站 → 再回 71 字“还需选 1 站”；Turn 6（`6.36s`）点选第 3 站 → 才终于吐出 `1,888` 字长文 + 卡片！
   - **本质缺陷**：逐站单点往返（3 次独立网络请求）+ 1,888 字重复纯文本墙；完全可以在同一画布中支持 **1-Shot 批量勾选 3 站并一键确认**！
2. **`ExposureChoiceLedger` 跨领域闭环严重不对称**：
   - `data-prod` 实测：`energy` 为 `2 chosen / 22 pending`（Wave 1 已打通），但 `travel` 仍为 **`0 chosen / 23 pending`**！即便用户走完 `c=e97485` 全 6 轮，账本仍无 1 条 `travel` 闭环记录（因 3 站选完后自动成单未写账本，且“确认路线”按钮埋在 1,888 字长文下方）。
3. **家庭节能初版仍存在 10–22s 阻塞 TTFT**（`sr_8-Tj9BV` `21.90s`、`sr_35lkqRj` `9.58s`）：
   - `EnergyPlanner.generate_plan()` 仅需 **20–40ms** 即产出 100% 通过守卫与效用评分的完整方案，但 `EnergyHandler.execute()` 同步阻塞等待非流式 JSON `reasoner.explain()` 完成，再一次性吐出结果——且在 `draft` 阶段还把该长输出截断至 `≤280` 字！
4. **简单知识问答仍有 2.7–3.0s 冗余理解耗时**（`sr_TiBOSbc` `10.23s`）：
   - `patterns.py:22` 的 `KNOWLEDGE_REQUEST` 漏掉常见家电/节能口语问法（`几度|多少度|最省电|省电吗|费电吗|怎么调|怎么设`），且 `router.py:139, 166, 185` 在确定性规则已 100% 命中后**仍同步调用 `self._jev()`**（白烧 1.2–3.0s）；同时 `GREEN_AGENT_LOOP_PARALLEL_GATHER` 默认仍为 `'0'`（串行查 4 源）。

---

## 3. 人因工程学（Human Factors / Cognitive Ergonomics）深度诊断

基于 Sweller 认知负荷理论、Hick-Hyman 定律、Fitts 定律、Norman 执行/评估双鸿沟、Nielsen 0.1/1/10s 延迟感知阈值与 WCAG 2.1 AA 标准，对线上前端进行了逐行量化审计：

| 人因维度 | 实测现状（含精确代码位置） | 量化瓶颈 |
|---|---|---|
| **1. 认知负荷与信息冗余（Sweller CLT）** | 单轮确认态最多同时堆叠 **9–13 个界面区域**：`#task-stack-bar` + `.msg-slot-meta`（3 控件）+ `.msg-slot-primary`（含 `.ga-route-preview` 重复 4 指标）+ `.answer-body`（`index.html:5645` 仅 `≥1400` 字才折叠，导致 500–1399 字长文在卡片下方完整重复！）+ `.ga-studio`（展开 Tab 1 后 `.umx-list` 与主卡片重复渲染 2 份排行！）+ `.msg-slot-footer`（4 子区）+ `#company-panel`（永不自动收起）。 | **3× 进度追踪器**（`.trace-panel` / `#company-panel` / Studio Tab 4）、**3× 报告入口**、**2–3× 重复方案列表** |
| **2. 决策复杂度（Hick-Hyman）** | 单轮已确认节能卡片折叠态含 **26 个可点击目标**（展开调音台/打卡达 **37 个**）；出行选路态含 **27–39 个可点击目标**。 | 远超工作记忆 $7 \pm 2$ 组块上限 |
| **3. 触控工效与 390px 视口饥饿（Fitts 定律）** | `.ga-dock-pill`（~25px）、`.thx-btn`/`.thx-bchip`（~26px）、`.umx-preset`（~25px）、`.ga-mem-act`（~21px）、`.feedback-btn`（32px）、`.send-btn`（38/40px）均低于 WCAG 2.5.5 / Apple HIG `44px` 触控标准；390×844 移动端固定顶底栏占 `232px`（27.5%），若 `#company-panel` 未收起则吞噬 **49–61% 屏幕高度**。 | 移动端误触率高、单轮需滑 4–6 屏 |
| **4. 执行与评估双鸿沟（Norman）** | ① `energy-card.js:90-94` 浏览非主标签时主绿按钮变成「返回推荐方案再确认」（点击竟切回旧标签而非确认当前方案！）；② `utility-mixer.js:433` 拖动滑块原地重排了已确认卡片，但“保存偏好”仅作用于下轮，心智模型割裂；③ `index.html:4552` `streamBubble.replaceWith(deliveredMessage)` 造成 **400–600px 剧烈布局跳动**；④ `#company-panel` 完成后滞留底部。 | 操作预期与视觉反馈不一致 |
| **5. 延迟感知黑箱（Nielsen 0.1/1/10s）** | `1–10s` 工具执行期 `liveTraceBox` 默认折叠，用户只见 3 条静态骨架条；主卡片与高德地图必须等全部 LLM 文字写完 `done` 才延迟渲染，且高德 SDK（`travel-map.js:127`）在 `done` 之后才懒加载再拖 1–3s。 | 体感仍偏“慢速纯文本 LLM” |
| **6. 视觉工效与对比度（WCAG AA）** | `--cx-muted: #72857c` 在 `#fcfdfc` 上对比度仅 **~3.7:1（不达标）**；`.welcome-hint` **~3.2:1**；`.feedback-btn` 0.62 透明度仅 **~2.1:1**；正文行宽 `820px`（约 52 个汉字/行，超出中文最佳阅读行宽 30–40 字）；全站混用 7 种不同主绿色。 | 弱视/强光下辅助信息难辨、长文易串行 |

---

## 4. 前沿文献与业界标杆映射

- **A2UI（Google）+ AG-UI（CopilotKit）渐进式受控组件流**（2025–2026）：拒绝让 LLM 输出不可控长文本或随意重排布局，通过受控事件流（`card_preview` / `surface_patch`）先渲染确定性受控组件目录，再以 Progressive Disclosure（渐进披露）折叠次要细节，消除布局抖动（Layout Thrashing）与外源认知负荷。
- **Anthropic *Building Effective Agents* & OpenAI Codex**：确定性规则路由优先于模型路由（零延迟零成本）、只读取证并发扇出、单焦点简洁流式工作区。
- **Sweller 认知负荷理论 + Norman 双鸿沟 + Nielsen 0.1/1/10s 阈值**：严格执行「一屏一主焦点、卡片优先且正文自动折叠摘要、触控热区 ≥40–44px、无 `replaceWith` 跳动」。
- **Contextual Bandits（Thompson Sampling）+ Plackett-Luce 在线偏好学习 + Reflexion 反事实回放门禁**：将 Wave 3 的单域静态支架升级为跨会话、跨领域、有界可消融的行为策略自进化闭环（直击论文 RQ1–RQ3）。

---

## 5. 分波次实施蓝图（Wave 8 → Wave 10，零增预算、独立验证与回退）

### Wave 8：人因工程学深度减负 + 1-Shot 批量出行画布 + 零风险热路径提速
- **人因 UI 减负（前端）**：
  1. **Card-First 严格折叠**：有交互卡片时，`organizeAnswer()` 阈值由 `1400字` 降至 `180字`（仅保留 1 句核心摘要，其余收进「展开文字解读」），并合并 3 处重复报告入口为 1 处主入口；
  2. **去重双排行与滞留面板**：Studio Tab 1 传入 `compact: true` 隐藏重复 `.umx-list`（主卡片已原地重排）；`#company-panel` 在对话 `done` 后自动折叠/收起，释放移动端 180–280px 视口；
  3. **WCAG AA 与中文排版工效**：`--cx-muted` 加深至 `#51665d`（对比度 `5.9:1`）、`.feedback-btn` 常态透明度升至 `0.85`、正文 `.answer-body` 最大行宽约束至 `680px`（~38 汉字/行）、移动端触控控件统一 `min-height: 40–44px`；
  4. **出行 3 站 1-Shot 批量勾选确认**（直击 `c=e97485` 6 轮 4 分 08 秒痛点）：在 `travel-map.js` 行程选站画布支持一次勾选多站后一键提交，并在成单时自动调用 `ExposureChoiceLedger.record_choice(...)` 彻底打通 `travel` 账本（`0/23 → 闭环`）。
- **零风险热路径提速（后端，涉及决策 D4 / D5）**：
  5. **确定性快路径门禁**：`router.py:139, 166, 185` 在规则 100% 命中时跳过同步 `_jev()`；`patterns.py:22` 补齐家电/节能 FAQ 问法（`几度|多少度|最省电|省电吗|费电吗|怎么调|怎么设`）；`ProfileMiningSkill` 加 `0.1ms` 事实信号预检门禁；
  6. **并行取证默认开启 + 纯事实 QA 剪枝**：`GREEN_AGENT_LOOP_PARALLEL_GATHER` 默认 `'1'`，纯事实无个人代词 QA 跳过 `wiki.read`/`memory.recall`；预热高德 SDK。
- **预期收益**：出行多日游交互由 **6 轮 / 4m08s → 2 轮 / <25s**；简单 QA 首字延迟降 **5×–8×**；单轮页面垂直高度降 **~45%**、外源认知负荷降 **~40%**。

### Wave 9：真正非纯文本 LLM 的渐进式 `Card-Before-LLM` 流式协议（AG-UI / A2UI）
- 新增轻量级流式事件 `card_preview` 与 `surface_patch`（`src/server/routers/chat.py` + `runs.py` + 前端消费者）：
  - **家庭节能 `<350ms` 首屏出卡**：`EnergyPlanner.generate_plan()`（~40ms）通过守卫后立即推送 `card_preview` 渲染完整交互卡片；随后将 `draft` 说明与阻塞 JSON 解耦，直接以纯文本流式推送 2–3 句个性化解读（`on_delta`）并原地挂载，**彻底消除 `streamBubble.replaceWith()` 400–600px 跳动**与 12–25s 阻塞黑箱！
  - **纯事实 QA 共享缓存层（涉及决策 D6）**：对无个人代词的通用物理/政策 FAQ 增加独立缓存层（键：归一化问题 + RAG 语料版本 + 模型），热命中延迟由 `10–11s` 压至 **`<150ms`（70× 提速）**。

### Wave 10：跨会话行为策略自进化 RSI（直接赋能硕士论文 RQ1–RQ3）
- **Wave 10A（RQ3）**：`src/agent/behavior_closure.py` 新增**有界上下文 Thompson Sampling 干预框架 Bandit**（按 `(behavior_stage, barrier_bucket)` 在 4 个已审核干预话术臂间零成本在线学习，受 `GREEN_AGENT_RSI_FRAMING_BANDIT` 消融开关控制，绝不越过安全与阶段硬约束）。
- **Wave 10B（RQ2）**：将 Wave 3 `learn_online_preference_weights` 泛化至 **Travel 领域**（消费 `ExposureChoiceLedger` 中的 `{carbon, cost, duration, weather}` 维度特征，同享 `L∞ ≤ 0.15` 信任域与 `[0.05, 0.70]` 单纯形边界），补齐双领域对称性。
- **Wave 10C（RQ1）**：离线**失败轨迹根因聚类器 + 反事实回放门禁**（自动聚类 `rule_conflict` / `G1–G6` 修复 / 幻觉拦截模式，仅在冻结黄金集 + 反事实集 0 回归通过后签发 `replay_receipt` 晋升）。

---

## 6. 验证标准与科学诚实边界

- **隔离验证**：每波次独立 `publish_wave*.py` 受管构建 + 全量 Pytest & Playwright UI 契约测试 + 本地/公网 20 项探针 `all_ok: true` + 真机 Chrome Computer-Use 录屏（0 JS 报错 / 0 警告 / 0 5xx）。
- **四级证据严格隔离**：离线回放与消融标注 `OFFLINE_SIM`，生产遥测与真机耗时标注 `REAL_SERVICE_TECH`，绝不将技术指标推导为 `NATURAL_USER_HCI` 或 `MEASURED_CARBON`。

---

## 7. 需您拍板的 3 项策略决策（未回复前绝不静默启用）

1. **决策 D4 — 确定性规则命中后跳过同步 Jev 二次核验（`router.py:139, 166, 185`）**
   - **方案 A（推荐）**：当 `state_machine` 确定性规则 100% 命中明确指令（如「帮我做一份家庭节能方案」「确认方案」或显式 `plan_action`）时直接短路跳过同步 Jev HTTP 调用（每轮立省 `1.2–3.0s`），保留环境变量一键切回对照；
   - **方案 B**：保持同步 Jev 交叉校验不变；
   - **方案 C**：规则命中时主链路直接放行，仅后台异步 `shadow` 记录 Jev 诊断（零延迟影响）。
2. **决策 D5 — `GREEN_AGENT_LOOP_PARALLEL_GATHER` 默认值与纯事实 QA 剪枝**
   - **方案 A（推荐）**：默认开启并行取证（`'1'`），且对不含个人代词的通用事实问答自动跳过 `wiki.read` 与 `memory.recall`（省 2 次本地 I/O + 约 35% prompt token）；
   - **方案 B**：仅开启并行取证，保留所有 4 路取证源不做剪枝；
   - **方案 C**：保持当前默认串行（`'0'`）。
3. **决策 D6 — 通用纯事实 QA 独立共享缓存层（Wave 9）**
   - **方案 A（推荐）**：对零个人代词、无画像依赖的通用绿色知识 FAQ 启用独立缓存（键含语料版本号与模型名，热命中 `<150ms`，70× 提速），任何涉及个人情况的问题自动绕过；
   - **方案 B**：不增设通用 FAQ 缓存，保持每用户隔离缓存。
