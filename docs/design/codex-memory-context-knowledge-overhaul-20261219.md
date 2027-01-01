# Green Agent 记忆、上下文、任务栈与知识中台深度取证与 Codex 级重构蓝图（2026-12-19）

> **文档状态**：只读取证与总体设计已完成（未修改任何生产源码、数据库或线上受管 release `20261218-175102-15c58c`）。涉及架构策略、后台模型调用预算、浏览器会话连续性与受保护文件范围的 4 项决策（**M1–M4**）待用户确认后进入分波次实施、自动化验收与受管上线。  
> **隐私与合规声明**：全部生产数据库审计均采用只读内存快照（含 SQLite WAL 内存回放，零磁盘写锁），所有账号与会话均已脱敏为 `U01..U33`、`C001..C058`，正文不含真实用户原始对话、姓名、精确定位或密钥。对 Codex 记忆机制的分析严格基于公开开源仓库（`openai/codex`，Apache-2.0，如 `codex-rs/memories/` 与 `codex-rs/core/src/context_manager/`）及公开论文/技术文档（Claude Code、Letta/MemGPT、Zep/Graphiti、Mem0），不触碰或逆向任何闭源专有软件。

---

## 一、核心诊断结论（为什么“感觉完全没有记忆、一插话就失忆”）

经过四个专项团队（**线上对话取证 / 记忆与上下文架构 / 知识中台 / 产品与前端体验**）对 `data-prod/` 近 7 天（`2026-12-12 00:00 UTC` 至 `2026-12-19 02:04 UTC`，覆盖 **252 次 `stream_runs`、302 次 `agent_runs`、62 条短期会话、60 份对话状态、24 个生产 SQLite 库、441 次全量运行步骤及 `app.log`**）的逐行审计，结论非常明确：**这不是“模型偶发抽风”，而是代码接线断裂 + 无任务栈 + 上下文饥饿 + 前端会话断链共同导致的结构性失忆。**

### 1.1 五大触目惊心的生产实证数据（Dec 12–19，脱敏统计）

| 指标 | 近 7 天实测（n=252） | 近 2 天纯真实用户（Dec 17–19，n=67） | 核心根因 |
|---|---:|---:|---|
| **长期记忆召回（`memory.recall`）执行率** | **2 / 252（0.8%）** | **2 / 67（3.0%）** | `travel_planning`/`energy_planning`/`clarify` 在 `core.py:1241-1429` 提前返回，完全绕过 `CentralLoop`；且 `_recall_memories()` 只查 9 个硬编码数值线索。 |
| **画像落盘（`profile.save`）执行率** | 7 / 250（2.8%） | **0 / 65（0.0%）** | 67 轮真实对话零新增确认事实；`user_memories` 自 `2026-12-12 01:17` 起彻底停写。 |
| **向量库 RAG（`chroma.sqlite3` 960 chunks）命中率** | **7 / 252（2.8%）** | **0 / 67（0.0%）** | `knowledge_refs=[]` 占 100%；历史 441 轮中仅触发 13 次且**平均耗时 40.9 秒**（BGE Reranker 冷加载）；25.5% 向量库被 3 篇门户爬虫噪声污染。 |
| **Neo4j 企业级本体 v2（144 实体 / 92 关系）主链路调用率** | **0 / 252（0.0%）** | **0 / 67（0.0%）** | 后台每 10 分钟投影成功，但 `core.py:1251` 仍调旧 v1 词面共现（`unverified_lexical`）；MCP `ontology_reasoner` 因 `skill_router.py` 域映射错配（`"general"` vs `"policy"`）被隐藏；节能查的 `knowledge_graph.db` 为 **0 行**。 |
| **Profile Wiki 实际命中（`wiki_used=True`）** | 45 / 252（17.9%） | **2 / 67（3.0%）** | Dec 17–19 共查询 13 次，**9 次返回 `pages=0`（69.2% 未命中）**；后台总结 37%（32/86）因 `model_unavailable` 失败；另外 2 套 Obsidian 同步彻底失效。 |
| **短期历史折叠塌缩（`folded > 0`）** | **112 / 252（44.4%）** | 28 / 67（41.8%） | `keep_turns=3` + `history=1600` tokens（中文约 1 字=1 token），**7 次运行塌缩至 `kept=3`（仅剩 1 条系统摘要 + 1 轮历史）**。 |
| **工作记忆覆写告警风暴（`data-prod/logs/app.log`）** | **25,227 条 WARNING** | 持续每小时刷屏 | `scheduler.py:115-137` 每小时给所有历史死会话 `turn_count += 1`，反复互覆单键 `current_focus`（25,059 次）并刷写磁盘；`core.py:1132` 每轮写 `profile.confirmed`（152 次）却被 `context_pack.py:276` 立刻剥离。 |
| **跨任务插话 / 多轮节能脱轨率** | 跨领域切换 **2/2（100%）丢 `pending_tasks`** | 多轮节能 **3/3（100%）脱轨** | 无 `TaskStack`：`demand.py:222` 侧问清空 `active_domain`；跨城/切换不入栈；`household_plans` 56 条近期全为 `draft`（0 确认）；`exposure_records` 17/17 为 `pending`。 |
| **Jev 仲裁（OpenRouter `typesafe/jev-1.13`）** | **51 次 `http_403`**（17 采纳） | **27 / 27（100% 失败）** | 自 12 月 13 日中段起 100% `403`，单轮白等 1.0–13.7 秒（中位 2.7s，累计浪费 196.6s），失败后频繁塌缩进 `unknown/clarify`（直接诱发 `C001 T03-T04`、`C007 T01-T04`、`C009 T03` 卡死）。*(按约定保留至用户决策 J1–J4，不静默改动)* |

### 1.2 生产库全量清点（24 库 + 4 个“幽灵库”）

- **存在但已停滞 / 孤立的库**：
  - `long_term_memory.db`（19.4 MB）：`user_memories` 8,133 行（89.6% 属单账号 `U01`，98.9% 从未读取，最后写入 `2026-12-12 01:17`，线上 0 写 0 读）；`user_preferences` 0 行；`structured_memories` 仅 53 行（全 `semantic`，**0 条情景记忆、0 条程序性记忆**，最后写入 `2026-12-13 12:17`）。
- **已建表但为 0 行的空库**：
  - `belief_ledger.db`（`belief_events=0`）、`knowledge_graph.db`（`0/0/0`）、`behavior_tracker.db`（全表 0）、`energy_actions.db`（全表 0）、`agent_experience.db`（`lessons=0, evidence=0`）、`notes.db`（0）、`skill_market.db`（0）、`langgraph_checkpoints.db`（未建表）。
- **代码里写了但 `data-prod/` 中根本不存在的“幽灵库”**：
  - `cognitive_memory.db`（`CognitiveMemoryHub` 在 `src/` 下 **0 调用**）、`offload_artifacts.db`（外挂存储写入了提示调用 `read_offload`，但 `ToolRegistry` 里**没有 `read_offload` 工具**）、`reflexion_memory.db`（尚未落盘触发）。

### 1.3 典型线上失忆会话脱敏复盘（Dec 14–18）

- **`C001`（Dec 18 17:55，4 轮，节能脱轨卡死）**：T01 产出 896 字节能草案并追问精算槽位；T02 简短回复走早返（26 字，未调工具/LLM）；T03、T04 连续因 Jev `403` + 规则未覆盖跌入 `intent=unknown / act=clarify`（仅回 32 字、24 字），用户被迫放弃。
- **`C006` & `C009`（Dec 18，各 3 轮，错分流 + 原地失忆）**：T01 节能草案后，T02 被模型误分流为 `action_report`（纯通用聊天，脱离节能状态机）；`C006` T03 回到节能却重新生成几乎一样的 914 字草案并**重问同一批槽位**；`C009` T03 跌入 `unknown/clarify`，任务包络停在 `version=1, updates=0`。
- **`C007`（Dec 18 01:31，7 轮，4 连 `unknown` 死胡同）**：T01–T04 连续 4 轮自然提问（3 轮问句）在 Jev `403` 下全部落入 `unknown/clarify`（20–38 字兜底）；T05 起转出行后历史迅速触发 `fold=2 -> fold=6`。
- **`C003`（Dec 18 03:55，14 轮，报告失忆 + 槽位重问）**：T01 已产出 8 条出行路线，T02 紧接着索要报告却触发 `core.py:521-525` 报错 `已有出行报告不可恢复`（路线轮未写 `metadata.presentation`）；T04 已提供天数，T05 在 `hist(8->7, fold=2)` 时重问天数；T08–T14 叠到 `fold=20`。
- **`C010` & `C013`（跨领域切换丢任务）**：`energy -> travel` 与 `travel -> energy` 两次切换均将原 `task_envelope` 设为 `paused`，但 `pending_tasks` 仍为 `[]`，切换后彻底无任何恢复提示。
- **`C014` / `C015` / `C016`（状态脑裂 + 重复追问）**：多轮澄清中反复重问天数/风格；4 份状态出现 `request_state.origin != null` 而 `itinerary.origin == null`；另有 4 份在 T12 完成后 `session_state.task` 仍卡在 `step="collect_constraints", report_ready=false`。

---

## 二、“现实 vs 幻觉”真相总表（精确到 `file:line`）

| 子系统 | 代码是否存在 | 是否接入主链路 | 线上真实活性 | 是否真正影响回答 | 精确断链定位（`file:line`） |
|---|---|---|---|---|---|
| **短期记忆 & 上下文压缩** | 是 | 是，但严重截断且二次压缩 | 44.4% 折叠，7 次塌缩至 1 轮 | **严重失忆** | `core.py:4055` (`keep_turns=3`)；`context_compactor.py:43` (`history=1600` tokens)；`core.py:4070` 未传 `query` 致摘要丢普通事实；`llm/client.py:2307` 二次压缩；`core.py:2244` & `llm/client.py:2232` 在 `system` 前插入伪 `role="user"`；`demand.py:181` `recent[-6:]` 硬截断。 |
| **大内容外挂 (`ContextOffloadStore`)** | 是 | 半接线 | `offload_artifacts.db` 不存在 | **会导致工具输出黑洞** | `tool_dispatcher.py:664` >3000 字外挂并让模型调 `read_offload()`，但 `ToolRegistry` **无此工具**。 |
| **任务中断与恢复** | 无任务栈 | 扁平键互相覆写 | 100% 跨切丢 `pending_tasks`；100% 多轮节能脱轨 | **一插话即忘正在做什么** | `demand.py:222` 侧问清空 `active_domain=''` 致 7 处下游门禁失效（`travel/itinerary.py:27`, `travel/state.py:244`, `travel/recovery.py:10`, `state_machine.py:235`, `router.py:278`, `task_context.py:167`, `session_state.py:98`）；`demand.py:195-199` 切换不压栈；`core.py:1438,1488` 丢 `_pending_intake_suffix`；`core.py:1209` 侧问删 `travel_retry`；`state_machine.py:100-127` 出行问卷吞掉节能换题。 |
| **长期认知记忆 (`CognitiveMemoryHub` + `LongTermMemory` + `StructuredMemory`)** | 3 套并存 | **核心两套未接线** | `memory.recall` 仅 0.8%；`cognitive_memory.db` 不存在；`user_memories` 8133 条孤立 | **几乎为零** | `CognitiveMemoryHub` 全仓 0 调用；`core.py:3905-3920` `_update_memories` 不写长期记忆；`core.py:824-826` 未更新 `turn_count/message_count` 致巩固永不触发；`energy/handler.py:357` 硬编码 `include_memories=False`；`travel/handler.py:399` 硬编码 `recent_memories=[]`；`actions.py:43` `memory.recall` 可被模型跳过；`scheduler.py:115-137` 制造 25,059 条 `current_focus` 覆写垃圾告警。 |
| **向量库 & 三路 RRF (`Chroma` + `curated_v2`)** | 是（`curated_v2` 10 篇 36 chunks 已入库） | 仅通用少数分支 | 2.9% 历史触发，Dec 17–19 为 **0%**；均值 **40.9s** | **极少命中且截断为 200 字** | `rag_engine.py:204,905-968` `upsert_documents` 绕过 `storage_router` 致 25.5%（245/960）被门户噪声污染（162 chunks 来自单份 170KB 抓取）；`core.py:1672` `QUESTION` 跳过 RAG；`core.py:1705,2202,2290` 仍用 `get_summary()`（200 字）而非 `get_evidence_window(560)`；`rag_engine.py:550` Reranker 冷加载阻塞 41s。 |
| **Neo4j 企业级本体 v2（144E / 92R）** | 是（每 10 分钟投影成功） | **`core.py` 未调用** | **主链路 0% 命中** | **未产生推理影响** | `core.py:1251` 仍调旧 v1 词面共现（标注 `unverified` 禁用于政策数值）；`skill_router.py:62,169` `domain="general"` 与 `green-policy-audit-pack` 的 `"policy"` 不匹配隐藏了 MCP `ontology_reasoner`；`context_builder.py:427` 查空库 `knowledge_graph.db`（0 行）；Neo4j `ProfileFact` 100% 只写不读；`graphrag.py` 死代码。 |
| **Obsidian / Profile Wiki** | 3 套并存 | 2 套死掉，1 套弱接线 | 系统 A/B 死；系统 C 561 篇但 37% 总结失败、69.2% 检索 `pages=0` | **弱且冗余** | 系统 A `obsidian_sync.py` 指向不存在的 `Documents\Obsidian Vault` 每 5 分钟静默失败；系统 B `ObsidianWriter` 被 `core.py:1156` `candidate_only=True` 永久跳过；系统 C `wiki_retrieval.py:96` 版本号+5 域词面严苛过滤导致 69.2% 未命中，单程出行在 `core.py:1572` 弃用，且零记录对话决策/障碍/反思。 |
| **前端会话与 `/api/runs` 续接** | 是 | 多处静默断链 | 刷新/返回/续写均易新建空白会话 | **放大“秒失忆”体感** | `web/index.html:4508-4513` `persistConversationId()` 反而执行 `localStorage.removeItem`；`web/index.html:6509` `pageshow` 清屏新建；3 处流恢复/续写（`3905/3945/3994`）未恢复 `conversationId` 与 `_forceNewConversation=false`；`runs.py:302-319` `/continue` 复用 `start_new=True, conversation_id=None`；`runs.py:85-105` 缺 `plan_action` 校验、`best_location`、`command_id` 与归属校验；`conversation_archive.py:75-92` 回放丢失 `personalization`；`sendQuickMessage` 未重置 `lastSentQuickMessage`。 |

---

## 三、公开开源 Codex 记忆架构拆解（为什么半年前的事都记得）

参考公开开源仓库 **`openai/codex`（Apache-2.0，`codex-rs/memories/` 与 `codex-rs/core/src/context_manager/history.rs`）** 以及 **Claude Code / Letta (MemGPT) / Zep (Graphiti) / Mem0** 的公开设计，优秀 Agent 之所以能跨 6 个月记住用户且在长对话插话中不迷路，靠的不是“把所有聊天塞进上下文”，而是 **四层解耦机制**：

1. **Tier-0 常驻核心摘要（Codex `memory_summary.md` / Letta Core Memory Block）**：
   - 每个用户维护一份严格限长（约 800–1500 字）的**精炼常驻记忆摘要**，**无需等待关键词命中**，在任意新会话首轮即随系统指令注入。
   - 回答“我是谁、我住哪、我有哪些长期偏好/软约束、最近做过什么决策、上次遇到了什么障碍”。这就是“一开口就认识你、半年前的事也记得”的第一秘密。
2. **两阶段后台异步巩固流水线（Codex Phase 1 Rollout Extraction → Phase 2 Global Consolidation）**：
   - **Phase 1（逐会话/空闲提炼）**：会话结束或空闲后（脱敏密钥与隐私），异步将原始对话压缩为结构化 **Rollout Summary（会话纪要）** 与原子事实/决策/偏好条目（`ADD / UPDATE / SUPERSEDE / NOOP`，Mem0 模式），写入情景与语义库，**零主链路延迟**。
   - **Phase 2（全局合并巩固）**：加锁合并历史记忆与新增条目，用**双时态有效期（`t_valid_from / t_valid_until`，Zep/Graphiti 模式）**自然淘汰过期冲突（如“以前住北京、上月搬杭州”不硬删而是标为 `superseded`），按新鲜度 + 置顶权重 + 使用频次重写 `memory_summary.md` 与可读索引 `MEMORY.md`。
3. **按需深查工具（Codex `MEMORY.md` + `rollout_summaries/` / Letta Recall & Archival Tools）**：
   - 当用户追问“我上个月说的预算/那次南京方案怎么定的”时，模型可主动调用账号隔离的 `memory_search`（同时检索三区长期记忆 + 历史归档会话 FTS5）与 `memory_remember`（用户显式要求“记住…”时立即写盘并刷新 Tier-0），以及 `read_offload` 分页读取超长工具结果。
4. **外置确定性任务栈 + 保护首尾的结构化压缩（Externalized Task Stack & Structured Compaction）**：
   - 活跃任务和暂停任务**绝不依赖易被截断的聊天文本存活**，而是持久化在结构化任务栈（`TaskStack`）中并每轮投影进 `ContextPack`；旧对话被压缩成 `{用户约束, 已确认决定, 未决问题, 关键实体}` 滚动摘要，而不是丢掉 `query` 的残缺截断。

---

## 四、Green Agent 现象级“五支柱”重构蓝图

目标：不推翻现有经测试验证的出行/节能/信念/效用引擎，而是在现有 SQLite WAL + Neo4j + Chroma + Profile Wiki 底座上完成**真接线、去伪装、建任务栈、立双阶段记忆、做可见可信前端体验**。

### 支柱一（P0）：止血会话断链与 `/api/runs` 完整对齐
1. **流式恢复与续写彻底修通**：
   - 修复 `web/index.html` 全部 3 处恢复/续写入口（`maybeResumePersistedRun`、`resumePersistedRun`、`continueStreamRun`）：从 `run.conversation_id` / `result.conversation_id` 立即恢复 `conversationId` 并置 `_forceNewConversation = false`。
   - 修复 `src/server/routers/runs.py:302-319` `/continue`：显式覆盖 `request["start_new"] = False` 并补齐 `request["conversation_id"] = run.get("conversation_id")`。
   - 对齐 `POST /api/runs` 与 `/api/chat/enhanced`：补齐 `conversation_id` 归属校验、`plan_action` 合法性校验、`best_location` 位置解析、透传 `command_id`（消除错误恢复 404）。
   - 修复 `sendQuickMessage` 未清空 `lastSentQuickMessage` 导致的快捷按钮二次点击静默失效；修复 `C003 T02` 路线轮写入 `metadata.presentation` 摘要，避免紧接着要报告报 `已有出行报告不可恢复`。
   - 修复 `src/server/conversation_archive.py:75-92` 与前端历史回放：持久化并还原精简 `personalization` 摘要（含 `memory_recall`、`task_stack`、`html_report_url`、`belief_projection`），切换历史会话不再裸露纯文本。
2. **浏览器刷新 / 后退连续性策略**（见决策项 **M2**，严格对照 `PROJECT_MEMORY.md` 既有“新打开应开新会话”约束）。

### 支柱二（P0）：确定性 LIFO 任务栈（`TaskStack`）与抗失忆短时上下文
1. **新建 `src/agent/routing/task_stack.py`（持久化于 `dialogue_state.db`）**：
   - 定义有界 `TaskFrame` 栈（深度上限 4）：`frame_id, domain, kind, status (active|suspended|completed|cancelled), goal, updates[], dialogue_act, intake_state, payload, suspended_reason, version, updated_at`。
   - **插话 / 侧问（`interrupt`）**：**严禁清空 `active_domain` 或删除 `travel_retry`！** 保留栈顶 `TaskFrame` 完好；所有回复出口（通用 LLM、`chat_react`、`daily_action`、`location_query`）在 `chat_enhanced()` 出口**统一**挂接栈顶待答问卷或一行轻量续接提示（`“之前的【家庭节能草案】已为你暂存，随时可直接修改或回复「继续」”`）。
   - **跨域切换（`switch`）**：当前栈顶自动置 `suspended`（保留完整 `dialogue_act` 与 `intake_state`），新任务 `PUSH` 到栈顶；允许 `slot_answer()` 对明确跨域请求（节能↔出行）与日常行动请求安全逃逸并压栈，不再当成答非所问吞掉。
   - **完成 / 取消 / “继续”**：顶帧完成或取消后自动 `POP` 并唤醒下一帧 `suspended` 任务；用户说“继续 / 回到刚才的方案”无条件唤醒 `stack.top_live()`（彻底修复 `state_machine.py:235`）。
   - **解决旅行状态脑裂**：统一 `request_state.origin -> itinerary.origin` 同步，且 `agent_runs=done` 时同步推进 `session_state.task.step="completed", report_ready=True`。
   - **解决多轮节能脱轨**：在节能 `draft` 阶段为自然语言追问/确认/微调增加明确状态路由兜底（不再在无规则命中时跌入 `unknown/clarify` 或 `action_report`）。
2. **短期上下文升级 & 外挂闭环**：
   - 提升 `ContextBudget.history`：`1600 -> 4800` tokens（默认 `keep_turns=6`，近 4 轮原文 + 第 5–6 轮首尾保护，避免中文一轮长回复把历史压到只剩 1 轮）。
   - `_compact_history` 透传 `query=message`，消除 `llm/client.py:2307` 二次压缩，并维护结构化滚动会话摘要（`constraints / decisions / open_questions / entities`）存于 `session_state`。
   - 修复消息角色序：`core.py:2244` & `llm/client.py:2232` 将已确认画像提示改为 `role="system"`，确保 `system -> user/assistant` 严格交替。
   - 注册缺失的 **`read_offload(artifact_id, offset, limit)`** 账号隔离工具到 `ToolRegistry`，让 `tool_dispatcher.py:664` 的大内容外挂真正闭环。
   - 修复 `scheduler.py:115-137`（仅对 `message_count` 增长的脏会话执行巩固，不再每小时给死会话 `turn_count += 1`）并移除 `core.py:1132` 冗余 `profile.confirmed` 工作记忆写入 + 将同源幂等刷新日志降为 `DEBUG`——**100% 根除 25,227 条告警与磁盘抖动**。

### 支柱三（P1）：Codex 式两阶段长期记忆引擎（“记住半年前的事”）
1. **打通 `CognitiveMemoryHub` 为单一长期记忆总线（废弃孤立重复实现）**：
   - 接入 `GreenAgent.__init__`，统一 CoALA 三分区：
     - **情景记忆（Episodic，双时态 `t_valid_from / t_valid_until / status`）**：自动记录方案确认、路线选择、打卡结果、障碍反馈、用户自述事件与软偏好；新陈述与旧事实冲突时将旧条目标为 `superseded`（非破坏性演化）。
     - **语义记忆（Semantic）**：确认主画像 + 4 账本 `ScopedBeliefStore` + 对话提炼的用户长期偏好/软约束（严格标注 `source=user_chat, status=soft_memory`，绝不污染确定性数值核算）。
     - **程序性记忆（Procedural）**：门禁核验后的 `ExperienceStore` + `ReflexionMemoryStore` 跨回合教训。
   - 替换 `_hash_vector` 为复用 `RAGEngine` 本地向量模型（不可用时安全回退 `_hash_vector` + Bigram BM25），保留三路 RRF 融合。
   - 清理/归档 `long_term_memory.db` 中停写的 8,133 条旧 `user_memories`（只读迁移高价值确认摘要或归档保留，不再做无效夜间衰减）。
2. **Tier-0 常驻记忆摘要（`user_memory_summary` / `memory_summary.md`，≤ 800 字）**：
   - 每用户独立版本化存储（同步投影为 `profile-wiki/<uid>/memory_summary.md`），含三块带来源标记的内容：① 已确认核心画像与活跃约束；② 近期关键决策与开放承诺（带日期）；③ 长期对话偏好与显式要求记住的事项（严格脱敏、无密钥/无指令注入）。
   - **全路径默认注入**：进入 `ContextPack` 供给 `chat_enhanced`、`chat_react`、`EnergyHandler`（移除 `energy/handler.py:357` `include_memories=False`！）、`ItineraryHandler`（移除 `travel/handler.py:399` `recent_memories=[]`！）；将 `CentralLoop` 的 `memory.recall` 设为始终开启（或由 Tier-0 保底），杜绝 99.2% 跳过率。
3. **两阶段异步后台记忆流水线（Phase 1 + Phase 2）**：
   - 修复 `core.py:824-826` 统一回传消息计数，不再漏计节能/出行/ReAct 轮次。
   - **Phase 1（轮末/空闲异步提炼）**：单轮含显式偏好/决策/障碍/“记住…”时立即写盘；每满 3 轮或空闲 5 分钟异步提炼该会话 `rollout_summary` 与候选事实（默认确定性规则 + 可选轻量 LLM 提炼，见 **M1**）。
   - **Phase 2（全局巩固）**：合并去重、双时态冲突消解、衰减与置顶排序，原子刷新 Tier-0 `memory_summary.md` 与 `MEMORY.md`。
4. **注册 2 个账号隔离深查工具（Letta / Codex 模式）**：
   - `memory_search(query, partition="all", time_range=None, limit=5)`：联合检索三区长期记忆 + 历史归档会话（SQLite FTS5 全文检索），支持跨数月精准回溯“我之前说过什么”。
   - `memory_remember(fact, category="preference")`：响应“帮我记住…”显式写入，受 `delegation_level != 3` 只读门禁保护，并即时刷新 Tier-0。

### 支柱四（P1）：知识中台去伪存真（Vector + Neo4j v2 + Obsidian/Wiki 真联动）
1. **向量库去噪与提速（从 40.9 秒降到 < 500ms）**：
   - `rag_engine.py` 所有写入口（`upsert_documents` / `add_documents`）强制经过 `storage_router.classify_document()`，拦截并清理 245 个门户爬虫噪声切片，补齐 `storage_class`/`authority_tier`，对齐 Chroma 与 BM25 索引；同步仓库缺失的 `evidence/` 与 `methods/` 文档。
   - `core.py:1705,2202,2290` 与 `rag_engine.py:638` 全面改用 `get_evidence_window(query, max_length=560)`，告别 200 字截断。
   - `agent_warmup.py` 启动时本地离线预热 Reranker 并加 `300ms` 熔断器（冷态/超时自动回退三路 RRF + 权威层级加权，杜绝 41s 卡死）；将 ≥6 字的 `IntentType.QUESTION` 移出 `NO_RAG_INTENTS`，修正 `get_stats()` 虚假融合模式上报。
2. **Neo4j 企业级本体 v2 真正进入主链路**：
   - 升级 `core.py:1251` `read_graph()`：**优先调用 `enterprise_ontology.query_ontology_reasoning(query, region, stage, limit=5)`**，以真实 `authority_tier (A/B)` + `source_ref` + `evidence_status='verified_current'` 注入上下文；仅当 v2 无命中时回退旧 v1 词面共现。
   - 修复 `src/agent/skill_router.py:62,165-175` 域映射（支持 `policy` 域 / `pack.domains`），让 `green-policy-audit-pack` 的 5 个 MCP 工具（`ontology_reasoner`、`tariff_calculator`、`subsidy_matcher` 等）真正对政策/电价/国补/排放因子查询可见可用。
   - 替换 `src/agent/context_builder.py:427-443` 对空库 `knowledge_graph.db` 的查询为直接调用 `enterprise_ontology`（让家庭节能真正拿到本地阶梯峰谷电价、省级电网因子与家电国补推理）；停用或清理死代码 `graphrag.py` / `graph_enhancer.py`，并为 Neo4j `ProfileFact` 补上 `(用户地区)-[:适用政策]->(电价/国补)` 的可读回路径或停掉无效写入。
3. **Obsidian / Profile Wiki 统一为活的“用户认知档案”**：
   - 结束三套割裂：外部 `obsidian_sync.py` 仅在配置路径真实存在时启用并显式暴露健康状态（不再静默报错刷绿）；废弃被 `candidate_only=True` 永久跳过的死路径 `ObsidianWriter`，将全部用户可读 Markdown 统一归口至 `data-prod/profile-wiki/<uid>/`（支持一键导出为标准 Obsidian Vault `.md` 压缩包，零路径依赖）。
   - 为 `profile-wiki` 新增 3 类高价值动态页面：`memory_summary.md`（Tier-0 常驻摘要）、`decisions.md`（方案确认/路线选择/权重调整日志）、`barriers_lessons.md`（遇阻救援与 Reflexion 教训）。
   - 修复 `wiki_retrieval.py:96` 版本号严苛过滤与 5 域词面瓶颈（允许同账号有效页面降级召回 + 结合 `memory_summary.md` 兜底），修复 `wiki_synthesis.py` 37% `model_unavailable`（缺失用户 key 时采用确定性结构化模板保底）。
   - 统一 `knowledge_telemetry`（记录每轮 `rag / graph_v2 / wiki / memory_recall` 的实际触发、命中、耗时与注入字数），杜绝“看似跑了实则未用”。

### 支柱五（P1/P2）：Codex 级可见、可纠、可信的记忆与任务栈前端体验
1. **常驻任务栈顶栏（`#task-stack-bar`，38px 紧凑单行）**：
   - 存在活跃或暂存任务时显示：`当前任务 [家庭节能 · 草案] · 暂存 (1) [杭州3日行]`，支持**一键恢复（`task_resume`）/ 一键结束**，插话问知识时亲眼看见原任务安稳挂在上方，彻底消除“怕它忘了”的焦虑。
2. **活态记忆召回胶囊与溯源抽屉（置于 `.msg-slot-meta`）**：
   - 每轮（包括 `intake` / `draft` / `choosing`）若引用了记忆/图谱/Wiki，显示一行低干扰胶囊：`🧠 已调用 3 条记忆 · 🗺️ 本体推理 2 条 · +1 新记住`；展开可查看来源（Tier-0 / 情景 / 语义 / 本体 / Wiki），并支持行内 **`📌 置顶 / ✎ 纠正 / 🗑 遗忘`**。
3. **升级为四视图「记忆大脑（Memory Hub）」**（替代仅显示 24 格静态字段的旧弹窗）：
   - 由账号隔离的 `/api/memory/overview`、`/api/memory/items`、`/api/memory/pin`、`/api/memory/forget`、`/api/memory/summary`、`/api/memory/export-obsidian` 驱动：
     - ① **记忆时间线**（按月/周浏览情景记忆与会话纪要 `rollout_summaries`）
     - ② **事实与信念账本**（已确认画像、四元作用域信念、长期软偏好，支持一键纠错与置顶）
     - ③ **Obsidian / Wiki 笔记**（直接在线查看与编辑 `memory_summary.md`、`decisions.md`、`barriers_lessons.md`，支持一键导出标准 Obsidian Vault）
     - ④ **多维交互图谱**（展示用户事实 × 决策 × 本体政策关联，不再限死 24 格）。

---

## 五、需要用户拍板的 4 项决策表（M1–M4）

按项目协作约定，涉及后台模型开销、长期规则冲突点、受保护文件范围与发布节奏的 4 项决策须您明确选择后实施（未回复不推定同意）：

| 编号 | 决策事项 | 可选方案（推荐项标 ★） | 影响与预算 | 请回复 |
|---|---|---|---|---|
| **M1** | **Codex 两阶段记忆巩固（Phase 1/2）提炼策略** | **★ A（混合异步，推荐）**：规则/结构化事件零延迟实时落盘 + 会话满 3 轮或空闲 5 分钟后，在有可用账号 LLM key 时异步调用 1 次轻量总结生成 `rollout_summary` 与刷新 `memory_summary.md`（单次上限 ≤800 输出 token，无 key 自动降级为确定性模板巩固）<br>**B（纯确定性零额外 Token）**：全程不增加任何后台 LLM 调用，完全靠结构化事件 + 规则抽取 + 模板拼接生成 `memory_summary.md` | 方案 A 可精准记住“下月搬家/家里老人怕冷/上次觉得太赶”等自由口语情景记忆（逼近 Codex 跨月体感），每次会话额外耗约 0.5–1k token；方案 B 零 token 成本，但对非结构化自由口语的跨月提炼能力较弱。 | 同意 A / 选 B / 修改 |
| **M2** | **浏览器刷新与重新打开的会话连续性策略**（注：`PROJECT_MEMORY.md` 历史长期约束曾定“新打开 agent 应开始新会话”） | **★ A（同标签页连续 + 新标签页干净 + 一键接续，推荐）**：用 `sessionStorage` 保持当前标签页刷新/后退不断链，修复流续写 `conversationId` 丢失；**全新打开浏览器/新标签页**仍保持“新会话”（遵守既有约束），但顶部显示一条轻量「继续上次对话（含未完成任务）」一键接续横幅<br>**B（全跨刷新自动恢复上次会话）**：改用 `localStorage` 跨标签/重开自动回到上次会话，只有点「+ 新对话」才开新会话 | 方案 A 兼顾历史规范与日常防断链，且配合 Tier-0 `memory_summary.md`，即便开新会话也 100% 记住你是谁与过往决策；方案 B 体感最像桌面聊天软件，但变更了“新打开开新会话”旧约束。 | 同意 A / 选 B / 修改 |
| **M3** | **受保护工作区未提交文件 `src/memory/short_term.py` 的处理方式**（历史发布一直排除该未提交改动） | **★ A（不动受保护文件，推荐）**：保持 `src/memory/short_term.py` 原样不动，通过新增独立模块（如 `src/memory/archive_search.py` FTS5 归档检索 + `src/agent/context_compactor.py` 刷新逻辑）完成全部短时记忆与跨月回溯能力<br>**B（授权修改并纳入本轮受管发布）**：允许一并修复 `short_term.py` 多 worker 内存缓存读取一致性并纳入本次候选发布 | 方案 A 绝对不碰任何历史未提交改动，发布边界最干净；方案 B 代码更精简但会合并该未提交文件。 | 同意 A / 选 B / 修改 |
| **M4** | **实施与上线波次** | **★ A（两波次快速见效，推荐）**：**Wave 1（P0+P1 核心闭环上线）**先交付并上线：会话防断链 + `TaskStack` 防插话失忆 + 短期上下文升级 + `read_offload` + 清理 25,227 告警 + Codex Tier-0/两阶段长期记忆 + `memory_search/remember` + RAG 去噪/提速 + Neo4j v2 主链路接入 + Wiki 补全 + 任务栈顶栏与记忆召回胶囊；**Wave 2（P2 视觉升华上线）**升级四视图「记忆大脑 Memory Hub」与 Obsidian Vault 一键导出<br>**B（全量一次性实施并上线）**：支柱一至五一次性做完、全套测试+无头 Edge 视觉核验后单次受管发布 | 方案 A 风险隔离更清晰，Wave 1 可最快消除所有线上失忆痛点并实测验证；方案 B 一次到位但单次改动面更大。 | 同意 A / 选 B / 修改 |

> **附：关于 Jev（OpenRouter 100% `http_403`）的连带提醒**  
> 本次线上取证同时证实：近 2 天（Dec 17–19）OpenRouter `typesafe/jev-1.13` **27/27（100%）返回 `http_403`**（单轮白拖 1–13.7 秒，并直接导致 `C001 T03–T04`、`C007 T01–T04` 等连环 `unknown/clarify` 假失忆）。按 `AGENTS.md` 约定，本轮绝不静默改 Jev；如您希望在 Wave 1 一并止血，可顺手批复 [Jev 优化设计](jev-deep-optimization-20261218.md) 中的 **J1（增加连续 403 自动熔断器，立即省去 1–13.7s 白等）** 或完整 **J1–J4** 选项。

---

## 六、验证与回退计划（批准后执行）

1. **隔离自动化测试**：
   - 新增 `tests/test_codex_memory_task_stack_20261219.py`：覆盖（1）任务栈压栈/侧问不丢 `active_domain`/跨域切换恢复/`travel_retry` 保留；（2）多轮节能自然追问不脱轨与路线→报告续接；（3）Codex Tier-0 跨新会话首轮零关键词召回 + Phase 1/2 双时态冲突覆盖 + PII 脱敏 + `memory_search`/`memory_remember`/`read_offload` 账号隔离；（4）`Chroma` 噪声拦截 + 560 字证据窗 + Neo4j v2 主链路与 `policy` MCP 暴露 + `scheduler` 零覆写告警风暴；（5）`/api/runs` 归属校验与 `/continue` 不断链。
   - 运行既有全部现代回归套件（记忆、出行、节能、流式、安全与前次 179 项核心回归），确保 0 回归。
2. **无头 Edge 端到端与视觉核验**：
   - 桌面（1440px）与手机（390px）实测：刷新/续写不断链、任务栈顶栏一键恢复、插话侧问后原任务无缝衔接、记忆召回胶囊展开与置顶/遗忘交互、Memory Hub 四视图渲染与零溢出截图人工核验。
3. **受管发布与回退**：
   - 按 `scripts/release_manager.py` 限定候选文件（严守受保护未提交文件边界），发布前在线热备全部 `data-prod/*.db` 并校验 `PRAGMA quick_check=ok`，保留上一稳定 release `20261218-175102-15c58c` 作为秒级回退基线；上线后核验本机与 `https://greenagent.top` `/api/ready`、静态资源 SHA256、鉴权 401 及监督器 `restarts={server:0, tunnel:0}`。
