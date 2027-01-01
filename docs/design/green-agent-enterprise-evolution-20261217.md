# Green Agent 企业级全栈升华设计方案（2026-12-17）

- **日期**：2026-12-17
- **授权依据**：用户明确指令「权限全授予」，提出六大优化目标（知识库扩充与分类存储/Neo4j 企业级本体、短期/长期分层记忆与三路召回及双层评测、沙箱能力与双场景交互式 HTML 报告/技能市场升级为能力包、论文理论亮点可视化强化、借鉴 Codex 开源架构与 `asyncio` 异步、打磨出行与家庭节能双王牌场景及 MCP 能力扩展）。
- **合规边界声明**：不逆向或反编译任何闭源商业二进制程序；对标设计全部源自公开开源架构（如 Apache 2.0 协议的 OpenAI Codex CLI 架构、CoALA 认知记忆架构、MCP 2025-11-25 规范、Anthropic Skills/Domain Pack 生态规范）与本仓库既有代码实测审计。

---

## 一、现状只读审计证据汇总（已核实）

1. **知识库与 Neo4j**：
   - `knowledge_base/` 现存 125 份活跃 `.md`（另有 7 份隔离），其中 87% 字节为抓取新闻与冗长网页转储（`增量更新/` 含 200K 字符抓取稿，在 33 题 `curated` 检索中抢占 4/7 错题）；`methods` 仅 1 篇、`guide` 仅 3 篇、`data` 仅 1 篇。
   - `HybridRetriever` 使用未归一化的 `semantic*0.6 + bm25*0.4`，BM25 原始分（0–20+）压垮 Chroma 距离分（0.01–0.04）；`BM25Retriever` 每次查询对全库重复分词无倒排索引；`rag_engine.py:427` 切块分隔符缺失中文全角标点；`core.py` 将检索片段硬截断到 200 字符；无查询改写；`_default_rag_config()` 未读取 `src/config.py`。
   - 本机 Neo4j（`127.0.0.1:7474`）已在线运行，但目前仅有 61 个 `OntologyTerm`、11 条未验证正则 `SEMANTIC_CANDIDATE` 边与 965 条词面共现 `MENTIONS_CANDIDATE`；`_documents()` 未排除 `_quarantine/` 且无陈旧文档清理；缺少「普通文本→向量库 / 推理规则→Neo4j 本体」的分类存储路由。
2. **记忆与上下文**：
   - 本机未运行 Redis（6379 未监听），短期记忆依赖 SQLite WAL + 内存；`context_compactor.py` 摘要仅保留用户句、丢弃助手承诺；无大内容外挂存储（工具输出硬截 4000 字符）。
   - 长期记忆分散于 6 个存储；`StructuredMemory` 仅写 `semantic`、零 `episodic` 写入、仅正则/bigram 匹配无向量召回；`ScopedBeliefStore` 未桥接进 `ContextPack` 通用对话。
3. **评测体系**：
   - `eval_retrieval.py` 仅按文件 slug 单标签评测且拉取 `top_k=10`（偏离线上 `top_k=5`）；`eval_ragas.py` 用文档标题拼造伪 `ground_truth` 且有未定义 `_logger` 报错；缺乏「检索层证据完整性 + 生成层事实/数值/单位/拒答/脚手架」双层可复现评测。
4. **沙箱、技能市场、MCP 与异步**：
   - `src/utils/sandbox.py` 在 Windows 下无资源/进程树限制，`run_sandboxed()` 未被调用；`reports.py:serve_report` 缺 CSP 头且 `/api/reports/by-date/` 跳过归属检查；`doctor.py` 先 `exec_module` 后验哈希；`MarketSkillAPI.add_route` 未强制 `auth_required=True`；`installer.py:274` 返回值解包反序。
   - `src/mcp/client.py` 缺少 `request_id` 关联与 `stderr` 排空线程；`MCPRegistry.shutdown()` 未挂入 `lifecycle.py`；`ProgressiveSkillRouter` 过滤掉了所有 `mcp_*` 工具；`src/mcp/server.py` 同步阻塞事件循环。
   - `StreamRunStore` 每片 `partial_text = partial_text || ?` 具 $O(N^2)$ 锁竞争；`CHAT_MAX_WORKERS=8` 争夺 4 槽位 LLM/Tool 池；`OpenAIClient.achat()` 硬编码 `api.openai.com` 忽略 `base_url`；`tool_dispatcher.py` 双重线程池跳转。
5. **双王牌 HTML 报告与理论呈现**：
   - **关键缺陷**：`behavior_closure.py` 输出 `implementation_intention`，前端 `codex-stream.js` 读取 `if_then_plan`，导致家庭节能对话中 If-Then 执行意图卡从未渲染。
   - 出行报告目前仅客户端静态 `<iframe sandbox="">`、无服务端持久化、无互动控件；家庭节能完整 HTML 内联 407 KB `tailwind.js` 且默认需二次追问才生成；双方均未可视化呈现论文核心的 `utility_v2` 多属性效用拆解、舒适软降权透明池、TTM 五阶段进度、Beta-Bernoulli 能力难度阶梯与 6 类障碍自救闭环。

---

## 二、六大目标架构设计

### 模块 A：权威低碳知识扩充 + 分类存储路由 + Neo4j 企业级本体 v2
1. **新增 10 份权威可溯源知识文档**（`knowledge_base/curated_v2/`），均附完整 YAML 溯源头（`source_url`、`publisher`、`published_at`、`retrieved_at`、`authority_tier`、`valid_from`、`validity_status`、`storage_class`），覆盖：
   - 2023 全国/7大区域/31省电力二氧化碳排放因子（生态环境部公告〔2025〕47号）与 2024 电力碳足迹因子（0.5777）；
   - 北京/上海/广东/江苏/浙江/四川 居民阶梯电价与峰谷分时电价；
   - 发改环资〔2025〕1745号 2025–2026 消费品以旧换新（6类一级能效家电 15% 上限 1500 元 + 新能源车报废 12%/置换 8%）；
   - GB 12021.2—2025 冰箱新国标（含智能电网响应）、GB 21455 空调 APF、空气源热泵 COP 对比；
   - 中国交通运输人公里排放因子（高铁/地铁/公交/纯电/燃油车/民航）与核算边界；
   - 天然气（2.1622–2.18 kgCO₂/m³）、自来水隐含碳排、户用分布式光伏与发改办能源〔2024〕718号 V2G 车网互动；
   - 公民绿色低碳行为减排量化导则（T/ACEF031-2022）与六城碳普惠平台（北京/上海/广东/深圳/成都/武汉）；
   - 家庭节能全场景实操手册、低碳饮食与循环生活指南、行为科学破除知行鸿沟理论（TPB/TTM/COM-B/Gollwitzer If-Then 元分析 $d\approx 0.65$/Nudge）。
2. **分类存储路由器（`src/knowledge/storage_router.py`）**：
   - 将文档按 `storage_class` 或结构化特征自动分流：
     - `vector_text` → 向量库（ChromaDB + BM25 倒排索引）；
     - `ontology_reasoning` → Neo4j 企业级本体图谱（结构化实体/因子/政策条件/因果规则节点与带溯源属性关系）+ 向量库摘要锚点；
     - `hybrid` → 文本块入向量库、结构化推理规则入 Neo4j，以 `doc_id + content_hash` 双向锚定。
   - 同步修复 `neo4j_projection.py` 排除 `_quarantine/`、`_versions/` 并对陈旧受管文档/边执行幂等清理，**绝不触碰用户 Neo4j 中非 `green-agent` 管理的既有节点**。
3. **企业级本体 v2（`config/low_carbon_ontology.yaml` v2.0 + `src/knowledge/enterprise_ontology.py`）**：
   - 扩展 16 类实体与 20 类有向关系（`HAS_EMISSION_FACTOR`、`HAS_TARIFF_POLICY`、`QUALIFIES_FOR_SUBSIDY`、`MITIGATES_BARRIER`、`TRIGGERS_IN_STAGE`、`CO_BENEFITS`、`CONFLICTS_WITH`、`VALID_IN`、`SUPPORTED_BY_EVIDENCE` 等），统一标记 `managed_by='green-agent-ontology-v2'`。
   - 提供多跳推理查询 `query_ontology_reasoning(query, region=..., stage=..., barrier=...)`，在线直连本机 Neo4j（7474 HTTP），离线或连接异常时无缝降级为同源本地图谱推理，确保测试与线上高可用。

### 模块 B：分层记忆 v2 + 三路召回 + 双层评测体系
1. **短期记忆增强**：
   - **可插拔 Redis 热缓存（`src/memory/redis_cache.py`）**：实现零第三方依赖标准 RESP 协议客户端（支持 `REDIS_URL`、鉴权、`GET/SETEX/DEL/PING` 与连接超时保护）+ 进程内有界 LRU/TTL 缓存自动降级，写穿既有 SQLite WAL；
   - **大内容外挂存储（`src/memory/offload_store.py`）**：单条工具输出/检索原文/报告载荷超过阈值（默认 1200 字符）自动落盘为账户隔离外挂工件，上下文仅保留精简句柄 `[offload:<id> | <bytes>B | <summary>]`，支持按偏移分页回读，根治上下文爆炸；
   - **滑动窗口 + 滚动摘要压缩（`src/agent/context_compactor.py` v2）**：保留最近 $N$ 轮完整对话，将超出窗口的历史压缩为同时保留「用户事实/约束/更正 + 助手承诺/选定方案/未决事项」的结构化滚动摘要。
2. **长期记忆 CoALA 三分区多模存储（`src/memory/cognitive_memory.py`）**：
   - **情景记忆（Episodic）**：决策事件、打卡、障碍与调整轨迹 → 向量 + 时间衰减索引（SQLite）；
   - **语义记忆（Semantic）**：已核验画像事实、四元作用域信念账本（`ScopedBeliefStore`） → KV（`StructuredMemory`）+ Neo4j 本体图谱；
   - **程序性记忆（Procedural）**：经门禁验证的执行规则、领域包偏好与障碍应对策略 → 门禁化 KV / `ExperienceStore`；
   - 统一封装 `CognitiveMemoryHub`，打通 `ScopedBeliefStore` 到通用对话 `ContextPack` 的只读投影。
3. **三路召回 + RRF 融合 + 查询中心证据窗（`src/rag/query_rewriter.py`、`src/rag/retriever.py`、`src/rag/rag_engine.py`）**：
   - 重写 `BM25Retriever` 为真倒排索引 + 缓存词频（复杂度由 $O(N\cdot Q\cdot L)$ 降至 $O(\text{postings})$）；
   - 修复切块器中文标点分隔符，接线 `_default_rag_config()` 至 `src/config.py`，剔除噪音首页抓包对核心语料的污染；
   - 新增 `QueryRewriter`（领域同义词映射 + 口语归一化 + 多子查询改写，零网络延迟确定性为主）；
   - **三路召回融合**：Path 1（Dense Vector）+ Path 2（BM25 Keyword）+ Path 3（Rewritten Multi-Query），统一采用 **Reciprocal Rank Fusion（$\text{RRF}(d)=\sum_i \frac{w_i}{k+\text{rank}_i(d)},\, k=60$）** 取代未归一化加权求和；
   - 新增 `extract_evidence_window()` 查询中心证据窗，取代 200 字符盲截断，确保公式、排放因子数字、单位与边界条件完整进入上下文。
4. **检索层 + 生成层双层评测（`src/evaluation/two_layer_eval.py` + `tests/eval/green_two_layer_eval_v1.json`）**：
   - **检索层**：在真实 `top_k=5` 预算下评测 `Hit@5`、`Recall@5`、`MRR@5`、`nDCG@5` 与 **Evidence Completeness（关键数值/单位/条件存活率）**，直接对比旧「2 路原始加权 + 200 字截断」vs 新「3 路 RRF + 扩充知识库 + 查询证据窗 + 本体推理」；
   - **生成层**：使用真实参考要点、数字/单位精确校验、声明溯源覆盖率（Faithfulness/Groundedness）、拒答准确率（缺失边界陷阱题）与知行脚手架覆盖率，离线零网络可复现并固化基线对比报告。

### 模块 C：Codex 启发沙箱 v2 + 领域能力包技能市场 + MCP 与 `asyncio` 内核
1. **沙箱 v2（`src/utils/sandbox.py` + `src/agent/sandbox_runtime.py`）**：
   - 借鉴开源 Codex CLI 的 **SandboxPolicy（`read_only`/`workspace_write`/`artifact_render`）× ApprovalPolicy（`never`/`on_request`/`untrusted`）解耦契约**；
   - Windows 平台通过 Win32 `CreateJobObjectW` + `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` + 内存上限实现真实进程树与内存配额限制；
   - 新增 `ArtifactSandboxRunner`：在隔离 `-I` 子进程与严格配额内校验交互式 HTML 报告、执行确定性量化核验并校验无危险脚本/外链泄漏；
   - 同步修复 `reports.py`（补强 `Content-Security-Policy` 与 `by-date/` 归属保护）、`doctor.py`（先校验后加载）、`MarketSkillAPI.add_route`（强制 `auth_required=True`）及 `installer.py:274` 拆包缺陷。
2. **技能市场升级为「技能 + 领域能力包（Domain Packs）」（`src/skill_market/packs.py`、`packs/`、`src/server/routers/skills.py`、`web/skills.js`）**：
   - 定义标准 `pack.json`（v1）：声明 JSON 编排 DAG（节点、依赖边、critical/enrichment 角色、锁定门禁、最大自愈轮次）、Skill 清单、知识库绑定（向量集合 + Neo4j 本体域）、MCP 工具绑定、沙箱 HTML 报告模板与论文理论亮点；
   - 首批交付 3 个审计通过的企业级能力包：`low-carbon-travel-pack`（绿色低碳出行全能包）、`household-energy-pack`（个性化家庭节能全能包）、`green-policy-audit-pack`（双碳政策与碳普惠核查包）；
   - 新增 `/api/packs` 与 `/api/packs/detail` 接口；前端技能市场升级为「领域能力包 | 原子技能」双视图，可视化呈现 DAG 编排拓扑、绑定知识库/MCP/报告徽章及一键查看 JSON 编排规范。
3. **MCP 硬化、绿色领域 MCP 扩展与 `asyncio` 并发内核**：
   - 修复 `src/mcp/client.py`（`request_id` 响应关联表 + `stderr` 排空线程 + 断线重连）、`src/mcp/server.py`（`asyncio.to_thread`）、`lifecycle.py`（退出时优雅关闭 MCP 子进程），并在 `ProgressiveSkillRouter` 中按能力包绑定暴露 `mcp_*` 工具；
   - 新增 **`scripts/mcp_green_domain_server.py`**（挂载至 `config/mcp_servers.yaml`），提供 5 项高价值工具：`tariff_calculator`（6省市阶梯+峰谷电价）、`subsidy_matcher`（2025–2026 家电/汽车以旧换新补贴）、`carbon_inclusive_estimator`（6城碳普惠积分折算）、`ics_action_reminder`（If-Then 执行意图生成 `.ics` 日历提醒）、`ontology_reasoner`（Neo4j 多跳本体推理）；
   - 新增 **`src/agent/async_runtime.py`**：提供 `AsyncTaskRunner`（`asyncio.gather` + `Semaphore` 并发限流 + per-task `wait_for` 超时 + 取消传播 + 持久 `httpx.AsyncClient` 连接池 + 同步服务安全桥接），修复 `OpenAIClient.achat()` `base_url` 硬编码、`StreamRunStore` $O(N^2)$ 追加锁与 `BoundedLLMRuntime`/`BoundedToolRuntime` 槽位与 `CHAT_MAX_WORKERS` 失配。

### 模块 D：双王牌场景交互式 HTML 报告与论文理论视觉升华
1. **修复 If-Then 聊天卡片数据契约**：在 `behavior_closure.py` 与 `web/codex-stream.js` 同步兼容 `implementation_intention` / `if_then_plan`，使节能与出行对话在实时流式与历史恢复态均能稳定呈现执行意图卡与 TTM 阶段标识。
2. **绿色低碳出行交互式 HTML 报告（`src/agent/travel_reporter.py` + `src/agent/templates/travel_plan_report.html` + 升级 `skills/low-carbon-travel/assets/report.js`）**：
   - 单次出行与多日行程均可生成服务端持久化 + 聊天内嵌预览 + 全屏展开 + 离线下载的**高颜值交互式单文件 HTML 报告**；
   - 内置可视化模块：多方案碳排/时间/费用 SVG 对比图、**论文四维偏好权重（省碳/省时/省钱/舒适）交互试算滑块**（实时按 $S(a\mid W)$ 重算效用与堆叠贡献条）、**Harness G1–G6 六门禁核验印章**、**四元作用域信念与天气安全透视**、**TTM 五阶段 + Gollwitzer If-Then 执行意图卡（一键下载 `.ics` 日历）**、**6 类障碍一键切换备选方案**与碳普惠积分预估。
3. **个性化家庭节能交互式 HTML 报告（升级 `src/agent/html_reporter.py`、`src/agent/templates/energy_plan_report.html`、`web/energy-report.js`）**：
   - 以轻量自包含 CSS 取代 407 KB `tailwind.js` 体积负担，支持在聊天内直接嵌入高交互摘要并一键生成/打开完整交互 HTML；
   - 内置可视化模块：**`utility_v2` 多属性效用堆叠条 + 实时偏好权重试算滑块**、**舒适优先软降权 vs 可行池透明留存看板**、**本地阶梯/峰谷电价 + 2025–2026 以旧换新国补 + 空调/淋浴交互式情景计算器**、**TTM 五阶段进度条 + Beta-Bernoulli 能力阶梯 + If-Then 执行意图卡（含 `.ics` 导出）+ 6 类障碍一键自救抽屉**。
   - 所有交互式试算控件均明确标注「前端交互试算模拟，不篡改后端已核验数据与原始排序」，坚守证据真实性边界。

---

## 三、验证与回退计划

1. **隔离单元与集成测试**：
   - 新增全面测试集覆盖：权威知识分类路由、Neo4j 本体 v2 投影与多跳推理、Redis RESP 缓存与降级、大内容外挂存储、滑动窗口+滚动摘要、CoALA 三分区长期记忆、3 路召回+RRF、Win32 Job Object 沙箱与 `ArtifactSandboxRunner`、Domain Pack 清单与 `/api/packs`、MCP `request_id` 关联与 5 项绿色领域工具、`asyncio` 并发引擎、以及双王牌交互式 HTML 报告生成与安全 CSP。
   - 重跑既有回归测试（出行 146 项、节能/四支柱、记忆/Neo4j、技能市场、MCP、前端流式/UI 回归），确保零退化。
2. **双层检索与生成离线对照评测**：
   - 在隔离数据目录执行 Before（旧 2 路原始融合 + 200 字截断）vs After（3 路 RRF + 扩充权威语料 + 查询中心证据窗 + 本体推理）量化评测并留存 `docs/research/enterprise-evolution-20261217/eval_results.json`。
3. **多视口无头 Edge 浏览器视觉验收**：
   - 核验 1440 / 1280 / 390px 下：技能市场「领域能力包 + SVG DAG 拓扑」、出行与节能交互式 HTML 报告（权重滑块、If-Then 卡片、障碍急救、`.ics` 下载、零横向溢出、零控制台报错），人工审阅渲染截图。
4. **受管发布与一键回退**：
   - 执行 19 个生产 SQLite 在线热备 + `PRAGMA quick_check`，同步本机 Neo4j 企业级本体 v2，限定候选冻结与非目标 SHA256 校验，切换受管监督器至新 release，验证本机 `127.0.0.1:8001` 与公网 `https://greenagent.top` 全端点 `200` 及新资源 SHA256 一致。
   - **一键回退**：保留上一版本 `20261217-232926-7d72b5` 冻结目录与 `release.json` 指针备份；任何异常即时切回并重启受管进程，且 Neo4j v2 节点均带 `managed_by='green-agent-ontology-v2'` 可独立按标签清理回退。
