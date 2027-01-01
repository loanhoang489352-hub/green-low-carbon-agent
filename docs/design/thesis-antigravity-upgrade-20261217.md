# Green Agent 论文创新驱动与 Antigravity 级架构升级设计

日期：2026-12-17  
状态：**用户已全部批准 D1–D5（2026-12-17 00:24）**，按三期计划在隔离环境中实施与验证，暂不触发线上部署。  
固定论文题目：《基于消费者偏好建模的绿色智能体设计与实现》。

---

## 1. 目标与核心判断

本方案旨在同步解决四个高度耦合的目标，避免“工程堆砌与论文脱节”：
1. **回应论文十项答辩评审意见**（[评审记录](../operations/thesis-review-20261214.md)）：消除“静态终态等价”“软偏好硬排除”“减碳/少折腾同序”“五阶段前三项 0/10 差异”“口语改写 6/12 失效”等可被评委一针见血击穿的短板。
2. **吸收 22 份参考硕士论文的研究方法**（[对照精读](../research/thesis-comparison-20261213/reading.md)）：将刘嘉瑞（跨时间记忆融合与消融）、刘月（原则嵌入与 N7 闭环质检）、侯望哲（四类支架分离与自主性区分）、王思懿/彭跃（同候选池控制变量消融）、马翔宇/吴晓彤/李小雨/樊晓杰（决策透明、等量对照、模拟与真人分层）转化为可运行的工程模块与自动评测流水线。
3. **达到极致个性化与打破知行鸿沟**：从“把画像塞进 Prompt”升级为**作用域信念账本 → 可行性/效用/增量三层排序 → 执行意图（If-Then）与障碍诊断闭环 → 弹性失误恢复**。
4. **向 Antigravity 级前沿智能体架构收敛**：把 3,979 行 `core.py` 中割裂的四套执行循环、三套画像解析器、六套用户状态库、串行工具调度与大量死代码，重构为**统一 AgentRuntime + 渐进式技能加载 + 并行工具/有界子代理 + 可调工具的 Verify→Repair 闭环**，坚持“LLM 做柔软的规划理解，确定性代码做坚硬的约束、核算与证据守卫”。

---

## 2. 代码与论文现状深度审计依据（2026-12-17 核实）

### 2.1 运行架构瓶颈（对比前沿自主智能体）
| 维度 | 现状实证（文件与行号） | 核心缺陷 |
|---|---|---|
| **执行循环四分五裂** | `src/agent/core.py:856-1844` 含 4 套独立循环：`CentralLoop`（限 5 个只读检索动作，最多 2 次模型选择，`src/agent/loop/loop.py:18-326`）、`run_domain`（固定 6 阶段状态机，`src/agent/domain_execution.py:53-189`）、`run_react_loop`（仅 `general+advise` 可达，`core.py:1384-1392`）、单次 `generate_with_llm`（不能调工具，`core.py:1561-1843`） | 复合任务（如“算我家节电并规划周末低碳出行”）被路由硬切进单一分支；普通问答无法补调工具，领域流无法自由扩展。 |
| **自纠与重规划受限** | `EnergyHandler.revise()` 抛出 `NotImplementedError`（`energy/handler.py:345-346`）；`ItineraryHandler.revise()` 仅删站不重查（`travel/handler.py:783-793`）；`Reflector` 仅改写文本不能补调工具（`reflector.py:143-179`） | 发现证据缺口、路径未覆盖或约束冲突时无法真正自主修复。 |
| **工具与技能机制脱节** | `run_react_loop` 串行执行 `tool_calls`（`tool_dispatcher.py:504-566`）且把全量 `ToolRegistry` 灌入 Prompt（`core.py:2196`）；`SkillRegistry` 未接入主推理循环；子代理仅 `EvidenceDispatcher` 硬编码 `hotel/reading` 两类非 LLM 任务（`travel/evidence_subagents.py:118-223`） | Prompt 噪声大、无法并行扇出、技能市场与推理循环割裂。 |
| **记忆与上下文分裂 + 死代码** | `SessionStateStore`/`ExperienceStore` 未接入普通聊天（`llm/client.py:2278`）；`MemoryConsolidator` 仅在普通聊天末尾触发（`core.py:1804-1823`），节能/出行/ReAct 提前返回跳过整合；`src/agent/planner/`、`memory_agent.cascaded_recall`、`rag/graphrag.py`、`profile_graph.query_personalized_actions` 等 0 调用 | 上下文跨分支不一致；源码膨胀（86,382 物理行）且维护负担高。 |
| **工作区与发布基线** | 生产运行 `20261213-104055-8aed00`；`green-lean-20261216` 本地已验未上线，监督器应用加载已用 `2/3` 次（余 1 次不足以保障发布+回退） | 须先在隔离分支/目录完成新架构验证，上线前须先完成监督器预算维护。 |

### 2.2 个性化与知行鸿沟瓶颈（直击论文评审意见）
1. **静态终态等价与软/硬约束混淆（评审意见 01、02）**：
   - `src/agent/energy/constraint_application.py:67-70` 将软偏好 `priority == 'comfort'` 直接映射为**硬删除** 4 个行动（`_COMFORT`），无法区分“相对更看重舒适”与“绝对不可接受”。
   - 仅有单字段、单轮的整句正则 `one_turn_priority`（`conversation_facts.py:159-162`），多天/条件临时障碍（如“本周家里来客人”“膝伤两周少走路”“下雨不骑车”）无数据模型与过期恢复机制。
   - 自然口语改写依赖脆性正则，冻结后 12 句诊断仅通过 `6/12`（`docs/research/green-lean-20261216/probe.py`）。
2. **跨领域排序失效与画像空转（评审意见 03、05、07）**：
   - `src/agent/energy/planner.py:262-265`：`money` 按 `(-cny, difficulty, id)` 排，其余所有目标（`easy`/`comfort`/`environment`/`eco`）落入完全相同的 `(difficulty, id)`，导致减碳与少折腾同序；`jev_ranker` 默认关闭。
   - `src/agent/tools/extended.py:1242-1328`：出行评分使用全局硬编码权重 `{carbon: 0.4, cost: 0.2, duration: 0.2, weather: 0.2}`，`RouteHandler` 与 `ItineraryHandler` 均未注入用户偏好权重或个人步行/体力/预算约束。
   - `src/user_profile/personalized_recommender.py`：`_compute_category_weight()` 与 `record_recommendation_feedback()` 为 0 调用；`income_adj`/`family_adj`/`knowledge_level` 计算后未参与排序；五阶段在难度过滤中塌缩为三档（`意向 == 准备`）；`get_suggestion_strategy()` 在 LLM 聊天分支被丢弃（`core.py:2841-2870`）。
3. **知行鸿沟干预处于“影子隔离”状态（评审意见 06、08）**：
   - `BehaviorStore` + Beta-Bernoulli 后验（`src/agent/behavior.py`）在 `config/behavior_support.json` 中锁死 `shadow`，主链路 0 调用。
   - `theory_profile.py` 在 `config/theory_profile.json` 中锁死 `ranking: unchanged`，仅在通用/ReAct 聊天命中单一固定行为时注入一行通用提示，节能与出行完全不可见。
   - `WeeklyEnergy`（`energy/weekly.py`）的 6 类障碍中，仅 `unsupported`/`already` 回流筛选，`comfort`/`family`/`forgot` 只输出静态文案，不降难度、不切个人行动、不生成执行意图；`scheduler.py` 有 0 个用户复盘任务；`ActionTracker.get_streak()` 漏一天即归零，易诱发放弃效应。

---

## 3. 四大升级支柱方案

### 支柱一：作用域信念与偏好修订引擎（`ScopedBeliefEngine`，论文主创新 #1）

**模块位置**：新增 `src/user_profile/belief_ledger.py` + `src/user_profile/belief_extractor.py`，逐步统一 `conversation_facts.py` / `domain_mining.py` / `core.py:_parse_household_hints` / `profile_mining_skill.py`。

#### 1.1 四元分账数据模型（统一符号表，回应评审意见 02）
每条记录为不可变事件（支持 `supersedes` 修订链与 `retracted` 撤销），投影为当前有效状态 `BeliefProjection(user_id, domain, now, context)`：
| 账本类别 | 符号 | 含义与示例 | 决策作用层 | 生命周期（Scope） |
|---|---|---|---|---|
| **客观事实与资源权限** | $F$ | 家电清单、人口、面积、是否用燃气、有无自行车、城市电价 | **可行集过滤 + 收益缩放** | `standing_fact`（直到明确更正） |
| **既有行为基线** | $B_0$ | “早已合并洗涤”“空调平时就开 26℃”“每天坐地铁通勤” | **增量剔除 + 防重复计碳** | `standing_habit`（可撤回/更正） |
| **作用域约束与障碍** | $C(\sigma)$ | `single_turn`（就这次）；`date_bounded`（本周来客人/未来7天膝伤）；`context_conditional`（下雨不骑车/家人在不调温）；`standing_rejection`（以后别推骑车） | **条件生效的硬排除；到期或条件解除自动恢复候选资格** | 显式 `scope_type` + `valid_until` / `trigger_condition` |
| **多属性软偏好** | $W$ | 对 `[cost, carbon, comfort, effort]` 的相对权重向量 $w \in \Delta^3$ | **可行集内效用排序（不暴力硬删候选）** | `standing_preference` + 允许 `temporary_overlay` |

#### 1.2 混合语义提取 + 确定性护栏（解决正则 6/12 泛化瓶颈）
- **Fast Path**：保留高确定性结构化表达与 UI 表单/按钮直写（0 LLM 延迟）。
- **Structured LLM Belief Extractor（受控 JSON Schema）**：当自然语言包含偏好/障碍/习惯/撤销语义且 Fast Path 未覆盖时，调用单次轻量结构化提取，将一句复合口语（如“平时想省钱，但这两周爸妈来住怕热，洗衣机本来就满载才洗”）拆解为多条带 `category / target / scope / valid_until / condition / attribution / quote_span / confidence` 的候选变更。
- **Deterministic Guard**：
  1. 原文锚点校验（`quote_span` 必须来自本轮用户原话，屏蔽假设/疑问/转述/第三方）；
  2. 冲突与歧义处理：对高置信度明确陈述直接落账并回显“本轮记下了什么 + 有效期 + 一键撤销”；对模糊拒绝（如“不了/算了”）**绝不升级为永久标签**，记为 `unknown_reason`，仅在会改变后续候选时发起 1 次可跳过的最小澄清（严格计入追问预算）。

---

### 支柱二：「可行性 × 多属性效用 × 增量收益」三层个性化决策引擎（论文创新 #2 & #3）

**模块位置**：新增 `src/agent/decision/scorer.py`（跨领域通用打分与曝光记录器），重构 `src/agent/energy/planner.py`、`src/agent/travel/strategies.py`、`src/agent/tools/extended.py`、`src/user_profile/personalized_recommender.py`。

#### 2.1 统一三层管道
1. **Layer 1 — 可行集与基线门禁 ($A_{elig} = A \cap F \setminus B_0 \setminus C_{active}$)**：
   - 保留现有全部确定性守卫（`GUARD_*`、天气安全门禁、设备/燃气/电热水器核验、碳排口径边界）。
   - 生成结构化 `DecisionAuditRecord`：记录全候选池、每条排除项的精确原因（归因于 $F$ / $B_0$ / $C(\sigma)$）、失效条件与撤销入口。
2. **Layer 2 — 可解释多属性效用排序（替代 `else: (difficulty, id)` 与硬编码出行权重）**：
   - 对每个合格候选 $a \in A_{elig}$，计算同向标准化属性向量 $\tilde{x}(a) = [\tilde{x}_{cost}, \tilde{x}_{carbon}, \tilde{x}_{comfort}, \tilde{x}_{effort}] \in [0, 1]^4$：
     $$S(a \mid W) = \sum_{j \in \{\text{cost, carbon, comfort, effort}\}} w_j \cdot \tilde{x}_j(a)$$
   - **关键学术与工程守则（回应评审意见 07）**：
     - **缺失不等于零**：对缺少可比量化减排/节费依据的行动，单列 `quantification_status = 'qualitative_only'`，不以 `0` 参与数值排序误导用户，而是显式展示“定性推荐理由 + 补充哪 1 项参数可解锁估算”；
     - **舒适不再等同硬删**：`comfort` 偏好调高 $w_{comfort}$（使“空调滤网清洁”“待机断电”等零舒适损失项自然排前，而“调高 1℃/缩短淋浴”留在备选并标出温和幅度），仅当用户明确设定 `standing_rejection` 或 `date_bounded` 舒适底线（如“这周家人怕热，不调空调”）才进入硬排除；
     - **家庭电价口径校准**：对齐北京等城市公开首档电价与 `factors.md` 复核值，并在敏感性测试中检查电价变化是否导致名次反转；
     - **绿色出行个性化**：将用户偏好权重 $W$、个人步行上限（默认或用户自设）、临时障碍（雨天/行李/伤病）接入 `TravelPlanningTool._recommend_route()` 与 `strategies.compare()`；跨城行程支持按依赖失效的局部重算（如仅改天气/单日限制时保留已确认酒店与未受影响路段）。
3. **Layer 3 — 曝光与选择账本（`ExposureChoiceLedger`）**：
   - 独立持久化每次决策的 `candidate_pool`、`excluded_with_reason`、`ranked_order`、`actually_shown_top_k`、`attribute_contributions`、`user_choice / no_choice / not_replied`。直接支撑论文 RQ2（区分“用户不愿选”与“系统没给看”）。

---

### 支柱三：打破「知行鸿沟」——行动支架、执行意图与失误恢复闭环（`ActionClosureEngine`）

**模块位置**：新增 `src/agent/behavior_closure.py`，升级 `src/agent/energy/weekly.py`、`src/agent/energy/tracker.py`、`src/user_profile/theory_profile.py`、`src/agent/behavior.py`、`src/agent/response.py`。

#### 3.1 阶段 × 控制感 × 障碍 → 四类结构化行动支架（解决 0/10 塌缩）
固定返回条数预算下，强制将**与用户当前目标行为最匹配的支架**置于首位结构化槽位（不再被通用贴士挤出前三位），并严格区分：
- **无意向 / 意向**（低准备度）：个人化收益-舒适透明权衡 + 最小无痛试水项（1 分钟级微行动）。
- **准备**（有意向未启动）：自动生成 **If-Then 执行意图卡（Implementation Intention）**——绑定用户的具体情境触发器（时间/地点/天气）+ 具体动作 + 应急备选（如：“明早若降雨 → 地铁 4 号线；若晴天 → 骑行至站点”）。
- **行动**（执行中遇阻）：**障碍诊断与动态排障**（修正原代码表 5-8 将行动阶段错配为“分享成果”的理论错位）。
- **维持**（已坚持）：习惯复盘、自主性归因巩固（回应对照论文侯望哲：避免用户把成功归功于工具而非自我效能）与防行为反弹提醒。

#### 3.2 六类障碍的算法级闭环响应（升级 `WeeklyEnergy` 并泛化至出行）
| 障碍类型 | 原系统行为 | 升级后闭环动作 |
|---|---|---|
| `comfort`（影响舒适） | 静态一句文案 | 自动执行 **Step-Down 降幅**（提供低幅度变体或零舒适损失替代项）+ 记录 `context_conditional` 舒适敏感度 |
| `family`（家人不同意） | 静态一句文案 | 切换 `autonomy_scope='solo_only'`（优先个人独立可完成行动）+ 提供非对抗式家庭协商建议 |
| `forgot`（忘记了） | 静态一句文案 | 引导绑定已有日常习惯锚点（Habit Stacking）+ 生成 If-Then 触发提示卡 |
| `temporary_barrier`（新增：临时受限） | 无此类型 | 写入 `C(date_bounded / context_conditional)`，到期自动恢复候选资格 |
| `unsupported`（设备不支持） | 仅周内临时排除 | 经用户确认后同步修订客观事实 $F$，支持一键更正恢复 |
| `already`（本来就在做） | 排除但缺增量核算 | 写入基线 $B_0$，排除出新增减排合计，自动递补下一高增量行动 |

#### 3.3 弹性打卡与失误恢复（Lapse Recovery）+ Beta-Bernoulli 自适应难度
- 改造 `ActionTracker`“漏一天即清零”的惩罚性 streak 为 **周弹性完成率 + 机会分母记录**：严格区分 `completed`、`partial`、`no_opportunity`（当天无机会，不计失败）、`lapsed_with_barrier`（记录障碍并触发降级微步）、`no_reply`（缺失，不推定拒绝）。
- 激活 `project_behavior()` 的 Beta-Bernoulli 条件完成率估计作为**难度阶梯调节器**（受实验开关控制，保留纯规则对照臂以支持论文消融）：连续高完成率时温和解锁进阶行动，连续受挫时自动降阶减摩擦，而非不断推送高难度方案。
- 在聊天工作台与小绿伴侣提供**低打扰复盘卡**（用户主动点击或明确开启后展示），不强迫、不羞辱。

---

### 支柱四：Antigravity 级统一智能体架构（`AgentRuntime v2`）

**架构演进图**：
```mermaid
flowchart TB
  U[用户输入 / 交互动作] --> RT[Unified AgentRuntime 统一循环]
  RT --> P[Perceive: ScopedBeliefEngine + 统一 ContextPack]
  P --> SR[Progressive Skill Router: 元数据路由 + 按需加载 Skill/Tool]
  SR --> PL[Plan & Act: LLM 规划 + 并行只读工具扇出 + 有界子代理]
  PL --> DT[确定性领域内核: EnergyPlanner / TravelTool / CarbonCalc / BeliefLedger]
  DT --> VR[Verify Gate: 约束/证据/数值/支架四重校验]
  VR -->|未通过且预算充足| RP[Tool-Capable Repair: 补查工具或局部重算]
  RP --> VR
  VR -->|需用户拍板| ASK[最小单步澄清 / 一键确认]
  VR -->|通过| OUT[结构化响应 + 透明决策溯源 + ExposureLedger]
  OUT --> MEM[全入口统一提交: STM + SessionState + Belief + Consolidation]
```

**六项具体工程升级**：
1. **四环合一，瘦身 `core.py`**：保留现有 `TurnRuntime` 预算/取消/鉴权基础设施，将 `CentralLoop`、`run_domain`、`run_react_loop` 与普通聊天收敛为单一 `AgentRuntime` 调度器——领域处理器降格为**受守卫的高可信工具/子工作流**，普通对话也能按需调用工具，多域复合任务无需靠脆弱正则硬分流。
2. **渐进式技能与工具加载**：首轮仅向规划器提供轻量技能清单（名称 + 1 句触发边界），命中后再按需注入对应 `SKILL.md` 规则与最小工具子集，消除全量 `ToolRegistry` 灌入导致的 Token 膨胀与误调用。
3. **并行工具扇出与通用有界只读子代理**：将 `tool_dispatcher.py:504` 的串行工具循环升级为并发执行（共享 `RunBudget` 原子配额与取消信号）；将 `EvidenceDispatcher` 泛化为可同时并行执行“多方案路线/酒店/政策/电价/天气核验”的有界只读子代理框架。
4. **可调工具的 Verify → Repair 闭环**：升级 `Reflector` 与 `domain.revise`，当校验器发现缺失路段、未核实因子、遗漏关键约束或支架错位时，允许在预算内发起定向补查或局部重算，而不是只改写文字或直接抛 `NotImplementedError`。
5. **统一上下文/记忆闭环 + 清理死代码**：让 `SessionStateStore`、`ScopedBeliefStore`、`MemoryConsolidator` 在节能/出行/通用对话全部一致生效；清理已核实的 0 调用死模块（`src/agent/planner/`、`memory_agent.cascaded_recall`、`rag/graphrag.py`、5 个 0 调用画像方法），实现真实源码净瘦身。
6. **内置论文级自动评测与消融套件（`tests/eval/thesis_benchmark/`）**：
   - 自动产出可直接用于论文第 5 章的三张核心主表（对应评审意见 10）：
     - **主表 1（RQ1 动态状态维护）**：同历史 + 同追问预算下，4 臂对照（初始冻结 / 全拒降权 / 最近值+简单TTL / 四元作用域信念引擎）+ 消融，统计误排率、误重推率、错写率、追问次数与复合口语解析率；
     - **主表 2（RQ2 同可行集多属性排序）**：对比旧排序 vs 多属性效用 $S(a)$ vs 等权基线，报告首项/前三项差异、电价敏感性与可比减排覆盖；
     - **主表 3（RQ3 支架送达与障碍闭环）**：固定位置预算下检验五阶段与六类障碍的功能分化及失误恢复表现，以及 Agent 端到端 Pass^k、局部重算成本降幅与 Token 效率。

---

## 4. 验证策略与回退边界

- **严格数据与环境隔离**：全部开发与评测在隔离临时 SQLite/目录运行，绝不触碰 `data-prod`、线上密钥、命名隧道、DNS 或 `8001` 端口；离线模拟、真实 LLM 评测与真人消费者实验严格分层记录，不混用口径。
- **分阶段交付与回归门禁**：每期改动保留原 `green-lean-20261216` 既有 667 项隔离测试作为基线回归，新增专项测试与论文基准脚本须 100% 通过后才进入下一期。
- **回退机制**：所有新引擎（`ScopedBeliefEngine`、多属性效用排序、`ActionClosureEngine`、统一 `AgentRuntime`）通过显式版本配置开关控制（同时也是论文消融对照臂的天然开关），任何阶段异常均可单开关无损回退至既有规则路径；线上发布须在监督器加载预算维护完成后、按限定候选与 19 库在线备份流程执行。

---

## 5. 需用户敲定的决策项（按 `AGENTS.md` 审批约定，未回复不推定同意）

| 编号 | 决策项 | 推荐方案（具体参数/范围） | 影响与预算 | 可选回复 |
|---|---|---|---|---|
| **D1** | **实施优先级与分期节奏** | **分 3 期推进**：① 期（P0 论文核心）：支柱一（四元作用域信念引擎+混合提取）+ 支柱二（节能/出行多属性效用排序+曝光账本）+ 论文主表 1/2 评测套件；② 期（P0 知行闭环）：支柱三（四类支架首位送达+If-Then 执行意图+6 类障碍闭环+弹性打卡）+ 主表 3 评测；③ 期（P1 Antigravity 架构）：支柱四（四环合一 `AgentRuntime`+渐进式技能+并行工具/子代理+Verify→Repair+死代码瘦身）。 | 先保论文最急迫的实验与答辩核心，再做底层架构大重构，风险最低、每期均可独立验证。 | 同意 / 拒绝 / 修改（如直接从架构重构起步） |
| **D2** | **多属性效用排序公式与“舒适优先”语义变更** | 启用 $S(a)=\sum w_j \tilde{x}_j(a)$（默认四维权重：均衡 `[0.25,0.25,0.25,0.25]`；省钱 `[0.55,0.15,0.15,0.15]`；减碳 `[0.15,0.55,0.15,0.15]`；舒适 `[0.15,0.10,0.55,0.20]`；少折腾 `[0.15,0.10,0.20,0.55]`）。**将“舒适优先”从硬删除改为软降权**，仅明确禁止/临时障碍时硬排除；旧硬删规则保留为论文对照臂 `rule_v1`。 | 直接解决评审意见 02 & 07（减碳/少折腾同序、软偏好当硬禁忌），会改变现有部分节能/出行排序断言（需同步更新预期并保留旧臂对比）。 | 同意 / 拒绝 / 修改权重或保留舒适硬删 |
| **D3** | **混合语义信念提取器的 LLM 调用策略** | Fast Path 确定性正则优先（0 成本）；仅当未命中且包含偏好/障碍/习惯/撤销触发词时，才调用 1 次轻量 JSON 结构化提取（复用现有已配置聊天模型，`max_tokens<=256, temperature=0`），并经确定性原文锚点守卫核验。 | 打破 6/12 正则天花板，支持多事实复合口语；仅在自然语言反馈轮增加 ≤1 次轻量模型调用（离线评测可用确定性/真实模型双口径运行）。 | 同意 / 拒绝 / 修改（如仅用纯规则扩展） |
| **D4** | **知行闭环接入与 `theory_profile` / `behavior_support` 解锁** | 在实验/新版策略下，将 `theory_profile`（TTM/TPB/ELM/SHIFT）与 `BehaviorStore` 接入节能/出行/聊天首位支架与难度阶梯调节，同时保留 `ranking=unchanged` 与 `shadow` 作为论文消融对照开关。 | 彻底解决“理论模块空转、五阶段 0/10 塌缩”；不破坏既有安全边界（缺回复/无机会绝不计失败，绝不编造减排量）。 | 同意 / 拒绝 / 修改 |
| **D5** | **工作区现有未提交改动与 `green-lean-20261216` 处置** | 先对当前工作区关键改动建立干净基线快照（不覆盖你其他未提交工作），新开发采用模块增量与开关隔离；**暂不触发线上部署**（当前监督器仅余 1/3 次加载预算），待 ①② 期离线+论文基准验完后，再统一走监督器维护与受管发布。 | 保护现有未提交成果与生产服务（`greenagent.top` / 8001 / `data-prod`）零风险。 | 同意 / 拒绝 / 修改（如希望立即同步发布） |
