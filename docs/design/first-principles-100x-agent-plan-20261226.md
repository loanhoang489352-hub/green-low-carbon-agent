# 第一性原理重构：绿色低碳智能体百倍体验跃升与可审计 RSI 进化总方案（2026-12-26）

- **制定主体**：AI 智能体研发与产品公司全员大动员（七大部门联合审计与架构评审）
- **基线版本**：`20261226-095705-0e3a80`（`https://greenagent.top`，`data-prod` 全量脱敏只读取证）
- **核心约束**：**不增加任何硬件/API 资源预算**、不牺牲任何功能、正确性、稳定性、隐私隔离与可维护性；严格服务硕士毕业论文（RQ1–RQ3 创新点、四级诚实边界、可复现消融实验）；**本阶段仅出方案，获批后分波次实施**。

---

## 一、正规 AI 智能体公司完整组织架构与治理机制

为克服此前“3 人临时小组”过于简陋的缺陷，建立对标 Anthropic / Codex / Linear 等一线 AI 原生产品公司的 **七大部门 + 七道门禁（G0–G6）** 正规研发治理体系：

```mermaid
flowchart TD
    CEO["1. Executive & Strategy (CEO / Chief Architect)<br/>路线图 · 资源约束 · 论文对齐 · Go/No-Go 终审"]
    R["2. Research Lab<br/>文献前沿 · 因果消融 · 论文 RQ1-RQ3"]
    D["3. Data & Forensics<br/>历史对话脱敏取证 · 遥测基线 · 语料版本"]
    S["4. Systems & Harness (CTO)<br/>临界路径 · KV-Cache · 并发 I/O · 流式传输"]
    P["5. Personalization, Memory & RSI<br/>ScopedBelief · 在线偏好学习 · 三层 RSI"]
    U["6. Product, Design & Generative UI<br/>非纯文本 A2UI · 1-Shot 画布 · 双向报告闭环"]
    Q["7. Eval, QA & Release (Gatekeeper)<br/>离线回放基准 · 诚实分层 · 受管发布与回退"]

    CEO --> R
    CEO --> D
    CEO --> S
    CEO --> P
    CEO --> U
    CEO --> Q
```

**强制上线门禁（一票否决）**：
- **G0（设计锁死）**：`docs/design/` 方案与回退完备；涉及 Jev/检索权重/默认决策器策略必须由用户明示拍板；
- **G1（隐私与归属）**：零 PII/密钥泄漏、账号级严格隔离、`ExposureChoiceLedger` 向后兼容；
- **G2（Harness 与性能）**：`comparable_carbon.py`、G1–G6 门禁、AST 沙箱零退化；P95 延迟与 Token 无回归；
- **G3（认知与 RSI 安全）**：信念作用域保真 100%、对抗句 0% 污染、RSI 离线回放门禁 0 回归；
- **G4（体验与无障碍）**：Playwright/Node 契约套件 100% 全绿、WCAG 2.1 AA、0 控制台/网络报错；
- **G5（评测与诚实分级）**：严格标注四级证据边界（`OFFLINE_SIM` / `REAL_SERVICE_TECH` / `NATURAL_USER_HCI` / `MEASURED_CARBON`）；
- **G6（受管发布）**：`preflight` → 25 库热备 → `apply` → 20/20 本地+公网校验 → 失败自动回退。

---

## 二、前沿文献与业界标杆（检索日期：2026-12-26）

1. **Agent Loop 与 Harness 工程**：Anthropic *Building Effective Agents* 与 *Effective Harnesses for Long-Running Agents*（2025–2026）明确指出：优先使用确定性 Workflow 与并行扇出，仅在任务高变异性时引入自主 Loop；长程可靠运行依赖 **Default-FAIL 契约 + 确定性 Oracle 校验 + 独立评估器**，而非让模型“自己批改作业”。
2. **自进化与有界 RSI（Recursive Self-Improvement）**：Gao et al., Princeton *A Survey of Self-Evolving Agents: What, When, How, and Where to Evolve*（`arXiv:2507.21046`）与 2026 RSI 综述指出：无确定性验证器的自由文本反思会退化为 Prompt 膨胀与**误进化（Misevolution / Alignment Drift）**；真正可靠的 RSI 必须将成功/失败轨迹蒸馏为**结构化技能/先验/规则**，并通过**可执行回放门禁**后再晋升。
3. **长程个性化记忆架构**：*Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory*（`arXiv:2504.19413`）vs *Letta/MemGPT*（`arXiv:2310.08560`）与 *MemoryBench*（`arXiv:2510.17281`）证明：通过抽取式 `ADD/UPDATE/DELETE/NOOP` 与图谱-向量混合状态机取代全量上下文堆叠，可在多会话基准（LoCoMo / LongMemEval）上降低高达 **91% P95 延迟**并显著减少上下文腐烂（Context Rot）。
4. **零成本推理加速与非纯文本生成式 UI**：
   - **DeepSeek 自动前缀 KV-Cache（Context Caching）**：对 token 0 起字节级一致的系统前缀 + 历史对话免重复 prefill，可降低 **90%–98% 缓存输入成本**并成倍压缩 TTFT；
   - **A2UI / MCP Apps 生成式界面协议**：以声明式受控组件目录与双向状态同步打破“纯文本聊天墙（Chat Wall）”桎梏。

---

## 三、真实生产数据全量脱敏取证（`data-prod` 基线）

基于 `data-prod/stream_runs.db`（42 天，**504 次运行**、24,338 条事件、29 个账号、130 段会话）与 `short_term.db`（65 天，**156 段会话**、1,196 条消息）的严格只读脱敏统计：

### 3.1 响应速度与“假流式”真相
| 意图类型 | 样本数 | E2E P50 | E2E P90 | E2E P99 / Max | TTFT P50 | **TTFT / E2E** |
|---|---:|---:|---:|---:|---:|---:|
| **全部完成 (`done`)** | **496** | **5.21s** | **17.04s** | **62.06s / 118.21s** | **4.97s** | **95.2%** |
| `travel_planning` | 398 | 4.33s | 13.78s | 26.43s / 35.21s | 4.12s | 95.1% |
| `energy_planning` | 40 | 8.17s | 22.24s | 28.98s / 32.86s | 8.05s | **98.4%** |
| `knowledge_query` | 11 | **62.06s** | **68.69s** | **113.25s / 118.21s** | **49.67s** | 80.0% |
| `react` | 9 | **43.68s** | **50.83s** | **54.72s / 55.15s** | **43.55s** | **99.7%** |

> **第一性原理诊断**：全站 **TTFT 占总耗时 95.2%**（节能 98.4%、ReAct 99.7%）——用户几乎在整个等待周期都在盯着空白气泡和转圈状态；唯一一次用户主动取消（`CANCELLED`）正发生在 **11.66s 零字输出**时。

### 3.2 耗时与失败根因分布
| 瓶颈环节 | 实测基线 | 真实代码根因（精确到行） |
|---|---|---|
| **RAG 同步阻塞** | P50 **42.67s** / Max **77.41s**（n=17） | `rag_engine.py` 同步 CPU 重排阻塞主线程，且 `core.py` 长期未对简单/回忆类前置跳过 |
| **Jev 路由失败税** | 失败率 **36.6%**（59/161，52× HTTP 403），白烧 **2.77–13.66s** | 无熔断器，连续 403 仍每轮同步等待超时/报错后回退（*调整策略需用户审批*） |
| **高德/天气串行无复用** | 工具 P50 **2.70s** / P90 **7.46s** / Max **28.04s**；路线失败率 **22.1%** | `amap_http.py:222` 强制 `Connection: close`；`extended.py:672-950` 单程 9–11 次串行 HTTPS，`journey.py:725-865` 多站 33+ 次串行 HTTPS |
| **公网轮询 + SQLite 写放大** | 每事件 +140–450ms 抖动；单轮 ~530 次全局锁事务 | `stream-client.js:350` 280–900ms 轮询休眠；`stream_runs.py:514` 每 Token 执行 `partial_text = partial_text || ?` $O(N^2)$ 写盘 |
| **KV-Cache 前缀破坏** | `cached_tokens ≈ 0%`，输入输出比 **38:1** | `core.py:2588,2627` `messages.insert(1, ...)` 插入每轮易变计划；`llm/client.py:2190-2320` 把易变时间戳/RAG 排在 `conversation_history` 之前 |
| **多轮出行瀑布流流失** | **47.7%** 进入补槽，**33.3%（14/42）中途流失**，最高陷入 **23 轮死循环**；仅 **10.2%** 到达 HTML 报告 | `index.html:3120` 每次只问 1 槽；`travel-map.js:814` 每次只确认 1 站；5–8 轮后才出完整方案 |
| **个性化与 RSI 闭环断裂** | `exposure_ledger.db` **42/42 (100%) 永久 `pending`**；记忆命中仅 **17.9%**；画像落盘仅 **2.6%**；`reflexion_memory.db` 仅 **3 条** | `travel/harness.py:784` `record_choice()` 传参签名错误静默 `TypeError`；`energy/handler.py` 从未调用；`compute_adaptive_difficulty` 在 `finalize()` 事后算、`max_difficulty` 未传入 `scorer.py`；`/api/behavior/barrier-rescue` 未落盘；`belief_ledger.py:752` 忽略 `_scope_rank` |

---

## 四、百倍体验与可审计 RSI 总体重构方案（四大支柱 · 零新增资源）

### 支柱一：第一性原理性能与 Harness/Loop 重构（真实提速 4–10×，体感 TTFT 提速 10–50×）
1. **传输与事件存储去瓶颈**：
   - `/api/runs/<id>/events` 升级为 **HTTP Long-Polling（`?after=N&wait=15`）** 挂载 `StreamHub.subscribe()`（保留 SSE 优先、代理缓冲时自动切换长轮询），事件推送延迟由 280–900ms 降至 **<10ms**；
   - `StreamRunStore.append_delta` 改为内存累加 + **120ms 节流合并刷盘**（终态与非 delta 事件即时落盘），消除 $O(N^2)$ 字符串拷贝与 90% SQLite 锁争用。
2. **字节级静态前缀 KV-Cache 对齐**：
   - 重排 `build_chat_prompt` 与 `chat_react` 消息序：**`[0] 静态系统指令与守卫` → `[1] 账号稳定画像（剥离易变时间戳）` → `[2..K] 只增不改的 conversation_history` → `[K+1] 本轮易变上下文（RAG/Wiki/记忆/定位/全局计划/技能指引）`**，删除 `core.py:2588,2627` 的 `insert(1)`；
   - 固定每域 `tools` 声明排序，释放 DeepSeek 自动前缀缓存（预计 **TTFT 降 2–4×，输入 Token 费用降 50%–75%**）。
3. **高德 + 天气并发扇出与 HTTP Keep-Alive 连接池**：
   - 将 `amap_http.py` 升级为线程安全 Keep-Alive 连接池，消除单轮 9–33 次重复 TCP+TLS 握手；
   - `_gaode_route` 改为 2 阶段并行（`起点地理编码 ∥ 终点地理编码` → `公交 ∥ 骑行 ∥ 自驾 ∥ 步行 ∥ 天气`），附带地理编码 30min / 天气 10min 内存 TTL 缓存；
   - `journey.py` 多站解析与相邻路段并行（有界 `max_workers=3~4`，保留 `copy_context()` 与 `RunBudget`）。
   - **收益**：单程路线 `3.5s → ~0.6s`（**6×**），多站行程 `20s → ~2.5s`（**8×**）。
4. **真流式 ReAct + 卡片优先秒出 + 回合级读缓存**：
   - `EnergyPlanner.generate_plan()` 耗时 `<30ms`，立即通过早期 `artifact` 事件推出现成方案卡，再流式输出 `reasoner.explain()`（体感 TTFUI **`4–8s → <0.2s`，提升 20–40×**）；
   - `run_react_loop` 接入流式 `tool_calls`/文本增量分发，终结“全部算完再逐行假流式”；
   - 在 `RunContext` 挂载回合级只读快照缓存（profile/household/state/history 每轮只读 1 次）并并行化 `CentralLoop.gather`。

### 支柱二：打通个性化死循环 + 三层有界可审计 RSI 架构（直接服务硕士论文 RQ1–RQ3）
1. **P0 修复四大隐性断点**：
   - 修复 `travel/harness.py:784` `record_choice()` 签名 `TypeError` 并在 `energy/handler.py` 补齐选择/跳过回写（将 `exposure_ledger` 闭环率从 **0% 提升至 ≥90%**）；
   - 修复 `belief_ledger.py:752` 严格执行 `single_turn > context_conditional > date_bounded > standing` 优先级，并向 `energy/handler.py:173` 传入 `eval_context`；
   - 将 `/api/behavior/barrier-rescue` 点击持久化写入 `ScopedBeliefStore` + `BehaviorStore`；
   - 修复 `scorer.py:524` 出行缺失碳排中性先验（与节能一致，杜绝缺碳路线变相加权）。
2. **Level 1 RSI — 在线有界偏好学习（$O(1)$ 确定性，0 额外 LLM 消耗）**：
   - 基于 `ExposureChoiceLedger` 真实点击/确认，对偏好权重 $\mathbf{w} \in \Delta^3$ 执行**信任域投影 Plackett-Luce 更新**：
     $$\mathbf{w}_{t+1} = \Pi_{\Delta^3, \epsilon}\!\left(\mathbf{w}_t + \eta_t \left(\tilde{\mathbf{x}}(a^*) - \sum_{a \in \mathcal{S}_t} P_{\mathbf{w}_t}(a)\,\tilde{\mathbf{x}}(a)\right)\right)$$
   - 步长衰减 $\eta_t = \eta_0/\sqrt{1+n_t}$、单次偏移上限 $\|\Delta \mathbf{w}\|_1 \le 0.08$、下界 $\epsilon=0.05$，并作为可审计/可撤销的 `BeliefEvent(source="choice_feedback")` 落盘，支持 IPW 曝光偏差解耦（对照 `independent_choice_ids`）。
3. **Level 2 RSI — 离线回放门禁驱动的轨迹蒸馏（零误进化漂移）**：
   - 从真实摩擦信号（用户纠错 8.3%、取消、工具/Schema 失败、`verdict != "complete"`）蒸馏**类型化候选补丁**（`tool_routing_prior` / `extractor_pattern_patch` / `procedural_routine`），**禁止**未经验证直接塞入 Prompt；
   - 必须通过自动化**离线回放回归门禁**（零编造数字、碳排边界完整、对抗句 0 污染、历史失败轨迹净改善且干净任务 0 回归），签发 `verification_receipt = sha256(replay_report)` 后晋升至 `CognitiveMemoryHub.procedural_routines` 与 `build_global_plan`；
   - 对 `reflexion_store.py` 实施因果归因扣分（若注入经验的回合遭纠错/取消则衰减置信度，`<0.40` 自动隔离）。
4. **Level 3 RSI — 行为闭环前置化（真正打破知行鸿沟）**：
   - 将 `compute_adaptive_difficulty()` 与 `diagnose_barriers_and_adapt()` 前移至 `EnergyPlanner.generate_plan()` 与 `score_travel_routes()` **之前**，让 `step_down/steady/stretch` 的 `max_difficulty` 真实参与候选筛选与微步变体替换；
   - 连续忘记自动轮换 `_IF_THEN_LIBRARY` 锚点，连续舒适/家人遇阻自动上调 `effort/comfort` 权重下界并优先独享零冲突动作。

### 支柱三：摆脱纯文本 LLM 桎梏 — Card-First + 1-Shot 画布 + 双向报告闭环
1. **Card-First 卡片优先倒置**：有结构化卡片（出行/行程/节能）的回合，卡片上方仅留 ≤160 字两行执行摘要，其余说明自动折叠至卡片下方 `<details>`（减少 60% 滚屏距离）；节能草稿任意标签（省钱/减碳/少折腾）支持**一键直接确认**，不再强迫退回推荐页或打字；`补充精算参数` 改为卡片内 3 框微表单；替换 `memory-continuity.js` 的阻塞式 `window.prompt`。
2. **5–8 轮瀑布流折叠为 1-Shot 交互画布**：
   - `openTravelIntakeForm` 一次性渲染全部缺失槽位（天数/日期/出发地+一键定位/风格），1 轮提交；
   - `mountItineraryCard` 一次性呈现 Day 1 全部候选站（每站内置 `[换这一站 ▾]` 浮层 + `[× 移除]`），提供 **`✓ 一键接受全部 3 站并生成路线与地图`** 批量确认（预计出行成单轮次从 P50=4 轮压缩至 **1–2 轮**，中断流失率 33.3% 降至 **<10%**）。
3. **`<200ms` 乐观骨架屏 + 就地水合**：发送瞬间弹出阶段进度条与骨架卡片，随 `trace/artifact` 事件逐块填充天气/路线，终态**就地水合**不再整泡 `replaceWith` 跳动。
4. **双向 HTML 报告闭环**：下载离线文件保持 `connect-src 'none'`；同源在线访问 `/api/reports/by-user/...` 启用 `connect-src 'self'`，报告内勾选打卡、遇阻芯片与权重保存实时回写 `/api/behavior/quick-checkin`、`/api/behavior/barrier-rescue`、`/api/utility-weights` 并通过 `BroadcastChannel('green-profile-refresh')` 同步回聊天标签页。

### 支柱四：硕士论文级验证矩阵与四级诚实边界

严格区分四级证据（绝不跨级外推）：`OFFLINE_SIM`（离线确定性模拟） / `REAL_SERVICE_TECH`（真实服务技术基准） / `NATURAL_USER_HCI`（知情同意自然人交互实验） / `MEASURED_CARBON`（实测水电/出行碳排，当前列为 Future Work）。

| 评测维度 | 核心指标 | 当前实测基线 | 重构目标（待批准） | 验证方法 | 证据层级 |
|---|---|---|---|---|---|
| **响应极限** | E2E P50 / P95、TTFT、单程/多站耗时 | P50 5.21s / P95 24.63s（近 50 轮 43.06s）；TTFT 占 95.2% | P50 ≤ **2.0s**、P95 ≤ **8.0s**、TTFUI **<0.3s**（**15–30×** 体感提速）；Token **-45%** | 100 条冻结回放基准 + 生产遥测分段对照 | `REAL_SERVICE_TECH` |
| **成单效率** | 出行首次成案轮次 (TTFP)、补槽流失率、报告转化率 | TTFP P50=4 轮、流失 **33.3%**、报告转化 **10.2%** | TTFP **1–2 轮**、流失 **<10%**、报告转化 **≥40%** | 40 条脱敏真实轨迹回放 + 实机 Computer-Use | `OFFLINE_SIM` + `NATURAL_USER_HCI` |
| **个性化闭环 (RQ1/RQ2)** | `ExposureChoiceLedger` 闭环率、4 臂配对消融约束违背率、独立选择偏差 | 闭环 **0/42 (0%)**；记忆命中 **17.9%**；在线学习 0 | 闭环 **≥90%**；4 臂配对约束违背 **-30%**、重复追问 **-25%**（McNemar $p<0.05$） | 隔离回放 4 臂消融 + 同源报告/卡片真实回写 | `OFFLINE_SIM` → `NATURAL_USER_HCI` |
| **有界 RSI (RQ3)** | 3 会话重复失败降幅、干净任务回归率、前置难度匹配率 | `reflexion_memory` 3 条、无学习曲线、难度仅事后装饰 | 重复失败 **-50%**、干净任务 **0% 回归**、0% 跨账号泄漏、难度前置匹配 **100%** | 30 名合成故障种子用户 3 会话纵贯回放 | `OFFLINE_SIM` + `REAL_SERVICE_TECH` |

---

## 五、实施波次规划与待用户拍板事项（按 `AGENTS.md` 规范）

### 建议分 4 个独立受管波次推进（每波次独立验收、独立发布、独立可回退）
- **Wave 1（零风险性能与闭环地基）**：长轮询 + 120ms 合并刷盘、KV-Cache 静态前缀重排、高德/天气并发扇出 + Keep-Alive + TTL 缓存、回合级读缓存；修复 `record_choice` `TypeError`、`belief_ledger` 作用域优先级、`/api/behavior/barrier-rescue` 落盘、`scorer` 缺碳中性先验。
- **Wave 2（非纯文本 A2UI 与 1-Shot 画布）**：Card-First 倒置、节能任意标签直确认与内联微表单、1-Shot 多槽出行表单 + 批量 3 站确认画布、`<200ms` 乐观骨架屏与就地水合、同源 HTML 报告双向打卡/遇阻/权重同步。
- **Wave 3（三层有界 RSI 与行为闭环前置）**：Level 1 信任域 Plackett-Luce 在线偏好学习（带开关方便 RQ2 消融）、Level 2 离线回放门禁与程序性记忆晋升 + 经验因果扣分、Level 3 自适应难度前移至 `EnergyPlanner`/`scorer.py`。
- **Wave 4（论文级评测基建）**：构建 40 条脱敏真实轨迹回放基准 `tests/eval/replay_benchmark_v1`、修复 `eval_ragas.py`、输出可直接入论文第 5 章的 Latency/Token Pareto 前沿与 RQ1–RQ3 消融表。

### ⚠️ 需用户明确拍板的 3 项策略决策（未回复前绝不静默启用）

1. **决策 D1 — 持续 403 的 Jev 路由熔断策略**（当前 `data-prod` 实测 Jev 失败率 **36.6%**，52 次 HTTP 403，每轮白烧 **2.8–13.6s**）：
   - **方案 A（推荐）**：保留 Jev 代码与配置不变，仅增加**连续 3 次 403 自动熔断冷却（15 分钟）**，冷却期内直走确定性规则（节省 ~3s/轮，OpenRouter 恢复后自动探活）；
   - **方案 B**：保持现状不加熔断，等待 OpenRouter 权限恢复；
   - **方案 C**：临时切回 `UNDERSTANDING_MODE=rules`。
   - 请回复：**D1 选 A / B / C（或修改）**。

2. **决策 D2 — `GREEN_AGENT_LOOP_DECIDER` 默认值**（当前默认 `model`，每轮知识问答先花 1.5–5s 调 1–2 次 LLM 去决定是否查本地耗时 <150ms 的 Wiki/Memory/Graph）：
   - **方案 A（推荐）**：默认改为 `rules` + 并行 `CentralLoop.gather`（知识问答直降 1.5–5s，省 1–2 次 LLM 调用），保留环境变量一键切回 `model` 做对照；
   - **方案 B**：保持默认 `model`。
   - 请回复：**D2 选 A / B（或修改）**。

3. **决策 D3 — 42.7s 同步 RAG 尾延迟优化边界**（当前 `rag_engine.py` 在 CPU 上重排 20 条候选需 42.7s P50，**不改动检索权重与模型**的前提下）：
   - **方案 A（推荐）**：不改动任何排序权重与模型，仅增加**查询结果短期内存缓存（TTL 10min）+ 软超时降级（如 8s 超时回退 BM25+向量融合结果并显式标注）**；
   - **方案 B**：先保持现状，仅先做 Wave 1–3，RAG 单独按 `retrieval-evaluation-jev-learning-plan-2026-10-15.md` 评测后再动。
   - 请回复：**D3 选 A / B（或修改）**。
