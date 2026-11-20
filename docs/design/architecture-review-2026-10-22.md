# 绿色低碳智能体：当前架构、主流方案对照与缺口

日期：2026-10-22。状态：**只读核查完成；本轮没有修复运行代码、改参数或部署**。本报告回答当前结构与架构缺口，不把历史介绍或框架名称当作实现证据。先行[核查计划](architecture-audit-plan-2026-10-22.md)，证据为当前受管release、公开知识与任务聚合只读统计、隔离合成探针和实际打开的官方文档。

## 结论

当前系统属于**确定性业务工作流＋模型工具循环＋分层记忆/画像＋公共RAG的混合式单体Agent**。家庭节能有可追溯因子与代码守卫，私人画像与公共知识分开，已有账号隔离和有限并发，这些设计适合低碳业务。主要差距集中在：不同执行入口的合同不一致、工具边界与预算、持久执行与保存回执、知识新鲜度和证据完整性、独立语义评测。

建议继续使用单体实现，先统一这几项合同；目前没有负载或质量证据要求整体迁框架、图数据库、全Obsidian或多Agent。固定域名已解决地址变化，机器与网络单点仍是当前部署条件。

## 一、当前架构总图

```mermaid
flowchart TB
  WEB[Web客户端：聊天 / 地图 / 画像Wiki / 笔记]
  EDGE[greenagent.top / Cloudflare named tunnel]
  API[本机HTTP：路由 / 鉴权 / 代理信任 / 限流]
  JOB[后台聊天池与轮询：默认8 worker + 16 pending<br/>账号互斥；进程内job状态]
  CORE[GreenAgent.chat_enhanced<br/>会话 / 明确事实提交 / 需求理解 / 业务分流]
  ENERGY[家庭节能与日常行动<br/>确定性措施、公式、因子和GUARD]
  TRAVEL[出行：精确导航与一般行程分流]
  REACT[一般建议/问候：ReAct模型选工具]
  GRAPH[可选LangGraph<br/>已构造；同类请求被前置ReAct遮蔽]
  QA[其它知识解释/普通生成路径]
  MODEL[按账号配置的统一LLM Client]
  TOOLS[工具与技能注册表<br/>高德 / 天气 / 搜索 / 受信任插件 / MCP适配]
  MEMORY[记忆与状态<br/>会话SQLite / 工作快照 / 长期SQLite / 任务包]
  PROFILE[主画像SQLite JSON + 图投影<br/>字段证据 / 约数 / 来源与修订]
  WIKI[私人分域Markdown Wiki<br/>独立检索 / 受控更正 / 后台模型总结]
  RAG[公共混合检索<br/>Chroma + BM25 / 条件BGE精排]
  SYNC[APScheduler知识同步<br/>来源抓取 / 哈希 / 政策SQLite与Markdown]
  FACTOR[碳因子注册表 + 静态设备/电价规则]
  TRACE[本轮trace / 日志 / 模型指标 / 用户反馈]
  WEB --> EDGE --> API --> JOB --> CORE
  CORE --> ENERGY
  CORE --> TRAVEL
  CORE --> REACT
  CORE --> QA
  CORE -.条件路径.-> GRAPH
  CORE <--> PROFILE
  CORE <--> MEMORY
  PROFILE --> WIKI
  WIKI -.选取相关页.-> MODEL
  FACTOR --> ENERGY
  ENERGY -.解释.-> MODEL
  TRAVEL --> TOOLS
  TRAVEL -.一般行程.-> MODEL
  REACT --> MODEL
  REACT --> TOOLS
  QA --> MODEL
  GRAPH --> MODEL
  SYNC --> RAG
  RAG --> REACT
  RAG --> QA
  MODEL --> TRACE
  TOOLS --> TRACE
  TRACE --> JOB
  JOB --> WEB
```

箭头表示模块调用或依赖，不表示每一轮都会执行全部模块。特别是记忆/任务包和证据标签尚未在每条模型分支保持等价，不能从总图的公共服务节点推断“每个入口都已读取所有记忆”。

可复用[Mermaid源图](../architecture/current-agent-20261022.mmd)和[SVG结构图](../architecture/current-agent-20261022.svg)另存。Canvas审查页分为当前架构、五类官方方案对照和优先缺口；正文是证据与状态的归档真本。

### 真实开关、并发和部署边界

生产配置请求`USE_REACT=true`、`USE_LANGGRAPH=true`、`UNDERSTANDING_MODE=hybrid`、`JEV_ROUTING_MODE=active`。受管启动未覆盖USE开关，筛选日志证明LangGraph曾成功初始化；但`core.py:924`的ReAct先于`:934`的LangGraph返回，不能把当前所有请求画为LangGraph执行。普通解释、确定性能源/出行、ReAct仍有不同链路。代码中的“双开关”也不能理解为同一请求同时运行两套引擎。

HTTP默认上限64请求线程，socket读超时15秒，body上限2MB；聊天默认8 worker、16 pending，每账号一次真实执行，停止后阻塞调用未退出前不释放槽位。公网使用任务轮询，旧同步/SSE与管理/内部端点已有阻断。这是后台线程＋有界排队，**不是没有异步能力，也不是持久分布式任务队列**。本轮没有测QPS、P95、最大在线人数或SLA。

固定域名仍通过当前电脑的隧道连接本机应用和SQLite/Chroma。登录用户模型按账号选择；全局默认provider/model不能代表每个账号。副本扩容会涉及跨进程账号锁、队列、数据库和索引一致性，需要单独设计。

## 二、数据与记忆如何组织

```mermaid
flowchart LR
  INPUT[当前输入及身份] --> FACT[明确事实抽取与短事务提交]
  FACT --> PROFILE[(主画像SQLite：字段＋证据＋图投影)]
  PROFILE --> WIKI[分域Markdown投影＋后台模型总结]
  WIKI --> WKRET[私人Wiki BM25＋少量直接邻页]
  INPUT --> STM[(短期对话SQLite)]
  STM --> HIST[最近3轮＋有界旧约束摘录]
  STM --> CONS[记忆整合]
  CONS --> WM[工作记忆JSON快照]
  CONS --> LTM[(长期记忆SQLite＋向量)]
  INPUT --> TASK[(每账户/会话任务包与补问状态)]
  PROFILE --> PACK[各模型入口上下文装配]
  WKRET --> PACK
  HIST --> PACK
  WM -.按入口消费.-> PACK
  LTM -.按入口消费.-> PACK
  TASK -.按入口消费.-> PACK
  PUBLIC[公开源] --> DOC[公共Markdown＋政策SQLite]
  DOC --> INDEX[标题分区与切块 → Chroma / BM25]
  INDEX --> PACK
  KG[(独立家庭解释KG：当前为空)] -.解释子图.-> PACK
```

- SQLite确认事实是运行时主存；Obsidian可读Markdown、模型总结是派生材料。推测、约数、未知/跳过和人工更正有独立状态。10月22日已修复的同步多字段保存、动态补问、页面刷新、同账号迟到保护和新会话隔离，不应再次列为未实现。
- task envelope保留原目标/顺序更新/版本，按账户与会话绑定；它持久化的是任务资料，尚不能恢复一个崩溃到一半的worker执行。
- 公共知识与私人Wiki分别检索；公共Chroma当前为**835块**，10月15日819块是旧快照。普通K5入口大致为向量池≤40→语义≤20，BM25≤20→合并≤20→条件BGE→最终≤5；Graph、工具等入口的预算另有差异。
- 家庭计算主要使用代码规则和因子注册表；解释读取的独立`knowledge_graph.db`本轮实体/关系/来源均0。公共RAG有内容不等于此KG已填充，更不能据空图认定全部计算失效。

## 三、与有代表性的公开Agent架构对照

比较对象是公开框架/平台和架构模式，不是市场份额排名，也不推测ChatGPT、豆包等闭源产品的内部实现。下面能力均以2026-10-22官方文档为据；安装框架不代表这些能力自动启用，版本和存储适配器组合仍须验收。

### LangGraph / LangChain

核心分工是显式图执行、thread检查点、跨thread Store；LangChain提供更高层Agent抽象，LangSmith另负责观测/评测。本项目已有任务状态、跨会话事实和可选StateGraph，但主入口仍有多个执行实现。值得借鉴统一状态/恢复协议、按节点持久化及副作用幂等，不能以“开了LangGraph”替代整条链路验收。[官方持久化](https://docs.langchain.com/oss/python/langgraph/persistence)

### OpenAI Agents SDK

核心是应用内Agent循环、工具、Session、守卫和追踪。宿主仍需负责部署、状态存储与批准决策。本项目的业务代码和模型Client可以继续保留；需要补的是统一工具执行和可恢复状态，而非单纯换一层SDK。SDK与托管Agents API能力不能混算。[官方SDK概览](https://developers.openai.com/api/docs/guides/agents/sdk)

### Google ADK

核心为Runner、Event、SessionService和MemoryService分工。本项目有对应模块，但状态来源和失败回执尚未完全统一。可借鉴事件化运行和会话/长期记忆边界；异步数据库驱动不自动带来多进程安全，人工确认与持久后端还存在官方列明的组合限制。[官方Session](https://adk.dev/sessions/session/)、[工具确认限制](https://adk.dev/tools-custom/confirmation/)

### Microsoft Agent Framework

当前官方将其描述为AutoGen与Semantic Kernel的直接后继，强调有类型执行器、显式工作流、共享状态、检查点与中间件。对本项目最有用的是统一每步骤输入/输出、错误与恢复合同；多Agent编排不是当前必需条件。[官方概览](https://learn.microsoft.com/en-us/agent-framework/overview/)

### Dify

这是应用平台层：Chatflow/Workflow组合模型、检索、工具、代码、条件和日志。本项目已经定制了较多领域守卫，迁移须保留这些合同。可先借鉴节点级轨迹、配置可见性、知识元数据与检索测试；重排器等能力仍需配置，不能因使用平台就默认已启用。[Workflow/Chatflow](https://docs.dify.ai/en/cloud/use-dify/build/workflow-chatflow)、[知识检索配置](https://docs.dify.ai/en/cloud/use-dify/knowledge/create-knowledge/setting-indexing-methods)

跨方案共同启示是：执行状态、上下文、工具、存储和质量评测要有清楚接口，而非增加组件数量。确定性碳核算＋受控LLM解释的组合符合按任务选用workflow/agent的原则；这是设计归纳，未运行框架性能排名。[Anthropic架构原则](https://www.anthropic.com/research/building-effective-agents)

全部官方链接及逐项边界另见[来源研究](architecture-framework-sources-2026-10-22.md)。

## 四、优先缺口及验收方向

以下“优先”指扩大内测前宜解决的工程边界；风险的存在不等于已被利用或已造成真实丢失。本轮不把所有问题称为安全漏洞。

### 1. 上下文规则未覆盖所有模型入口（优先）

`core.chat_react`有近期历史、分域画像、Wiki和RAG，却没有注入新task envelope、工作记忆和长期召回。当前一般建议优先走这条链，因此其它路径已修复不等于所有场景行为等价。根任务在受控`run_react_loop`下装配真实方法：近期历史存在，已存原任务标记未出现在payload，工作/长期召回均0次；没有发模型请求。见[消息探针](../operations/evidence/architecture-20261022/context-contract-probe.json)。这证明装配差异，不是总体遗忘率。

另有独立缺陷：`context_builder.py:267–273`重建家庭图事实时丢status/estimated/period，`:142–160`默认confidence=1.0；家庭解释可能将主存的约数呈现为精确字段。合成AST探针已复现，主画像/Wiki中的状态本身仍正确。

建议定义唯一ContextPack，包含任务约束、带证据的确认/估算事实、近期历史、相关记忆、分级知识和预算；所有保留入口用同一合同。验收从约数/更正经过主存→图→Wiki→最终模型payload不丢状态，并对每种ExecutionMode运行同一多轮题。

### 2. 工具网关的信任与失败策略不一致（优先）

`tool_dispatcher.py:57–66`权限检查异常后放行；`:84–93`只对user_id强制服务端值，其它city/location用setdefault，直接execute也未在该边界拒绝schema外参数。合成探针复现模型能覆盖定位上下文，且权限检查异常仍会执行。需要ReAct实际调用相关工具等条件；HTTP路由鉴权和正常确定性导航不能因此一概称为失效。

建议统一ToolRuntime：严格schema、服务端可信上下文不可被模型覆盖、权限异常拒绝、默认风险登记、工具输出验证及批准状态。新增工具/插件需继承相同规则；现有本地Python插件应明确为受信任扩展，不宣称沙箱。验收用无副作用工具夹具测试伪造身份/位置、schema外参数、权限服务故障和批准恢复。

### 3. 有界并发尚缺持久执行、幂等和真实保存回执（优先）

`chat_jobs.py:130–182`的job/account表在内存，每次重试生成新job；应用重启会丢执行状态。持久化聊天/任务包不等于持久队列。`short_term.py:122–225`写库异常会记录warning但调用方仍可收到True，`core.py:573–579`据此显示已保存。画像回执已修，不能推断会话保存也有同等保证。

建议先采用适合本机规模的持久任务/结果表、客户端请求幂等键、执行租约和阶段事件；消息与metadata事务提交并返回真实状态。验收在隔离worker入队、画像提交后、响应返回前故障重启，重复请求不重复副作用；模拟锁/磁盘故障不误报保存成功。

### 4. 步数限制未覆盖整轮时间、成本和上下文预算（优先/后续分层）

实际ReAct调度器直调execute，没有消费通用ToolExecutor的超时；max_steps=4也不能保证HTTP调用总数、总耗时和费用上限。取消已有槽位保护，但不能保证中断所有底层阻塞调用。

此外task_context.py的updates追加后全量JSON注入，没有统一token预算。纯合成200次补充形成65348字符（另一个中文夹具为42522字符）；这是**字符量观测，不是token数、已发生溢出或回答质量测量**。原目标保护不能靠无限追加所有内容。

建议统一run deadline、工具超时/重试/调用量和token费用预算，任务资料结构化最新值＋必要事件摘要，原始事件保留在存储按需取证。验收分别测正常、工具阻塞、嵌套重试、长更正链，不把“增加线程/扩大上下文”当唯一修复。

### 5. 当天知识更新仍有失败和漏跑机制（优先）

生产公开任务聚合：10月22日02:00尝试4源/4错，其中3项匹配TLS；10月21日skipped、0尝试。最近items_count>0为10月18日3项，不代表此后所有源均未检查。31个候选政策源中4个自动，另有2个低频知识源；数量不能代替覆盖和成功率。

代码仍有固定时点＋滚动24小时门槛、失败推进检查游标、进程调度无启动补跑。建议分别记录attempt/success、按自然日与类别到期、补跑和有界重试，先解决现有TLS出口再扩源。不得用关闭TLS验证作为修复。验收连续至少一周应执行/实执行/成功/失败/补跑和新鲜度目标。详见[数据审计D4](architecture-data-audit-2026-10-22.md)。

### 6. RAG命中后仍可能缺公式、单位和适用条件（优先）

1200字符块与MiniLM实际128token上限不对齐，BGE问题/文档对总预算512，常规生成又只取块前200字符；没有父子块/邻块证据窗、公式与表头完整性守卫。0.6向量变换分＋0.4原始BM25也未校准，多份配置定义存在生效歧义。10月15日819块的56.8%超长是历史统计，不能当835块当前错误率。

建议先统一有效配置和可见证据窗，按用户审阅的20题建立公式/表头/例外跨度验收，再比较token切块、父子块、融合和重排方案。当前不直接替换embedding、改K或跑120题；[既定学习计划](retrieval-evaluation-jev-learning-plan-2026-10-15.md)仍有效。

### 7. 公共知识、解释图谱与计算参数缺审核后版本联动（后续）

家庭解释KG的实体、边、来源当前均0；静态城市电价和设备措施不会随公共Markdown更新自动生效。保持计算规则受控是保护，但仅有source_ref字符串不能证明每个数值受来源支持。

建议逐值证据注册表包含公式/单位/地区/年份/边界/有效期与审核版本；公开新知识先入候选，验收后才更新可执行规则。解释图可从已审核规则投影，或明确停用空图。不要让普通网页/模型直接覆盖因子。

### 8. 质量评测未形成与线上一致的门禁（优先）

已有工程回归是真实资产，但525项通过不能转写成语义准确率。旧51题是单文件slug标签且参与调参；检索脚本为@10扩大候选预算，和线上K5不同；RAGAS把文档标题代标准答案并合并上下文块。20题先导仍待用户审标注，当前未正式合并/跑分。

建议修评测器装配、固定代码/语料/模型/实际预算和未见测试集；同时测最终答案、工具轨迹、证据充分性、画像事实、任务约束、更正/暂停/新会话和失败降级。用户已选择先审20题，后续按该流程推进，不用更多模型自评分代替审题。

### 9. 当前部署和隐私分享策略的条件风险（后续）

本机电源、网络、单实例与本地数据构成可用性单点，是用户现阶段明确选择，并非应擅自迁云的理由。已有探活、受管PID校验、备份和隧道恢复；后续先做可恢复告警和备份恢复演练，再据负载选云端/多副本。

报告采用随机secret能力链接，默认无到期/撤销；持链接可匿名读，是分享策略风险，未证实可枚举全部报告。现有路径校验、no-store/no-referrer和登录跨账号检查仍需保留。将来可选默认私有＋显式分享＋撤销/过期。

## 五、建议的实施顺序

1. 先做统一ContextPack与ToolRuntime：封住工具参数/权限异常边界，补ReAct任务记忆与约数元数据全链传递。
2. 再做任务幂等/持久结果及会话真实提交回执，统一时间/成本/上下文预算；暂时保留单体与SQLite。
3. 修知识同步的成功游标/自然日窗口/补跑及TLS，并建立可审核计算参数；对外显示真实新鲜度。
4. 按既定流程由用户审20题与标注，再决定检索、切块、rerank和语义门禁的具体参数。
5. 有实际容量/质量证据后再决定是否统一到LangGraph、采用其它SDK/平台、迁云或多副本；每一步需要回归和故障恢复验收。

以上是候选路线，不是本轮已实施成果。原10月22日已发布修复继续保留；本轮未重启应用、未写生产用户资料、未发生产模型或真实工具副作用请求。

## 六、证据入口与可复现范围

- [运行时专项](architecture-runtime-audit-2026-10-22.md)：开关优先级、已有保护、工具与队列边界。
- [数据专项](architecture-data-audit-2026-10-22.md)：主存/派生、当前公共索引与任务聚合、检索/计算/评测边界。
- [官方资料](architecture-framework-sources-2026-10-22.md)：五类框架及Anthropic原则。
- [证据目录](../operations/evidence/architecture-20261022/)：源码SHA、只读聚合、AST工具/约数探针、真实ReAct方法的受控payload装配和任务资料长度。
- [阶段实施记录](../operations/architecture-audit-2026-10-22.md)：本轮实际动作与未做事项。

本轮没有进行端到端攻击、生产故障注入、负载、模型基准或大样本真实对话评测；不能据此给吞吐、准确率、费用或市场排名。每条缺口的触发条件、已有保护与待验收范围应连同结论一起引用。
