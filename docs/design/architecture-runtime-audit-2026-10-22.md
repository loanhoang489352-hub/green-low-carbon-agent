# 当前运行时与编排架构核查

日期：2026-10-22。范围：只读代码、受管发布清单、无密钥的配置开关及筛选后的启动记录；没有读取用户对话，没有请求生产模型，没有改变配置、业务代码或部署。主任务方案见 `architecture-audit-plan-2026-10-22.md`。

## 一、结论与证据级别

本项目的真实主路径是**带确定性业务分流的单体 Agent 服务**，一般建议分支再进入模型选工具的 ReAct 循环。它已经有有限并发、账号互斥、身份校验、任务状态与三层记忆，并非只有一个提示词；但不能等同于具备持久工作流、可靠队列和统一工具策略的完整 Agent 运行平台。

本轮在 `.public-run/state.json` 核实受管实例位于本机、`127.0.0.1:8001`，以 named tunnel 提供 `https://greenagent.top/`。发布目录名沿用 `20261013-002655-93aa2b`，不能把目录日期当作当前代码日期。八个关键运行文件与工作区 SHA-256 相同，摘要归档在 `docs/operations/evidence/architecture-20261022/runtime-config-summary.json`。

`.env.prod` 请求 `USE_LANGGRAPH=true`、`USE_REACT=true`、`UNDERSTANDING_MODE=hybrid`、`JEV_ROUTING_MODE=active`。受管脚本读取该文件并强制公网鉴权/polling模式，没有改写 USE 开关；`main.py` 只有显式命令行开关才覆盖它们，受管启动没有这些参数。筛选启动记录也可见“LangGraph 引擎已初始化 (ReAct: False)”及“智能体初始化完成”。这证明 StateGraph 实例曾成功构造；**不证明某一真实用户请求经过它**。因为 `core.py:924` 的 ReAct 分支先返回，后面的 `core.py:934` LangGraph 分支在同一类 advise/greet 请求中通常被遮蔽。

服务默认模型配置是 DeepSeek / deepseek-chat，但登录账号的聊天入口要求各自 API key，并在 worker 设置账号模型上下文；不能据全局默认宣称所有用户必然使用同一模型。

## 二、用于总架构图的真实节点及连线

```mermaid
flowchart TD
  UI[浏览器：聊天 / 地图 / 画像 Wiki / 笔记]
  CF[固定域名 + Cloudflare TLS / named tunnel]
  HTTP[本机 127.0.0.1:8001\n有界 HTTP 请求线程]
  GATE[路由网关：请求大小 / 超时 / 代理信任\nIP限流 / 登录身份 / 管理权限 / 内部端点封锁]
  JOB[POST开始 / GET轮询 / POST停止\n账号所属检查]
  POOL[进程内任务表 + 8 worker / 16 pending\n每账号一次执行；取消后待真实退出才释放槽]
  CORE[懒加载单例 GreenAgent.chat_enhanced\n会话上下文 / 任务约束 / 画像提交 / 最终对话保存]
  ROUTE[需求理解：规则 + Jev / 模型回退\nDomain / Act / Relation]
  EN[家庭节能：确定性规划 / 因子计算 / 守卫\n可选模型解释 / HTML报告 / 精算补问]
  DAILY[单项个性化行动建议]
  TRAVEL[具体出行 / 多日行程分流\n高德路线及地图数据；一般行程用问答分支]
  REACT[建议 / 问候：ReAct\n最多4次模型选择循环 + 收尾 / 可选反思]
  ORDINARY[知识解释及其他确定性问答路径]
  GRAPH[可选 LangGraph StateGraph\n已构造；当前 ReAct 优先级遮蔽同类入口]
  MODELS[按账号选取的统一 LLM Client]
  REG[ToolRegistry / SkillExecutor\n启动加载受信任本地 Python 插件；可接 MCP]
  TOOLS[天气 / 搜索 / 出行 / 政策 / 画像 / 节能等工具]
  DATA[短期 SQLite / 工作记忆快照 / 长期 SQLite\n会话任务状态 / 确认画像 / 派生 Wiki]
  KNOW[公共知识 RAG + 联网补充]
  UI --> CF --> HTTP --> GATE --> JOB --> POOL --> CORE --> ROUTE
  ROUTE --> EN
  ROUTE --> DAILY
  ROUTE --> TRAVEL
  ROUTE --> REACT
  ROUTE --> ORDINARY
  ROUTE -.条件分支.-> GRAPH
  CORE <--> DATA
  REACT --> MODELS
  REACT --> REG --> TOOLS
  EN --> MODELS
  ORDINARY --> MODELS
  REACT --> KNOW
  ORDINARY --> KNOW
  TOOLS --> DATA
```

此图的箭头表示调用/消费关系，不表示全部功能每轮都会运行。家庭节能、单项行动、取消/澄清等在模型 ReAct 之前分流；确定性出行在后续按 TRAVEL_PLANNING 分流。LangGraph 不能画成覆盖整个 `chat_enhanced` 的唯一入口。

### 已有的运行保护

- `src/server/app.py:37`：有界 ThreadingHTTPServer，默认最多 64 请求线程；超出时直接 503，socket读超时默认15秒，body上限2 MB。
- `src/server/chat_jobs.py:123`、`:348`：默认8个实际 worker、16个排队任务、完成记录最多64条/保留600秒；每账号互斥。账号取消后，阻塞调用未真正结束前不释放并发预算。
- `src/server/app.py:113`：公网 polling 模式封锁旧同步/SSE执行入口，避免绕开 worker 配额；管理、工具、MCP、重载等内部端点另行封锁。
- `src/server/app.py:339`、`:383`：公网路由鉴权与管理员权限分别检查；`src/server/middleware/rate_limit.py:32` 只信任显式配置的TCP代理，非任意信任 XFF。
- `src/server/routers/chat.py:464`：聊天任务要求登录、校验消息和会话格式，强制使用登录身份；poll/cancel检查任务所属账号。
- `src/main.py:87`：懒加载单例有初始化锁，避免首批并发多次创建模型/Agent实例。
- 10月22日已发布的多字段画像提交、选填精算、会话任务保留与迟到响应保护不再作为本轮“未修问题”重复报告。

## 三、确认缺口与条件性风险

以下为静态链路证据和合成探针，不是生产攻击或负载测试。P1表示应在扩大内测前优先处理；P2表示架构整理或产品策略项。

### R1｜P1：进程内聊天任务没有重启恢复与请求幂等

- 证据：`src/server/chat_jobs.py:130` 的 `_jobs` 和 `:132` 的 `_accounts` 是普通进程内字典；`:182` 每次 start 生成新 job_id；`:320` poll只读此表。`src/server/routers/chat.py:464` 没有客户端幂等请求键。持久对话和持久任务状态并不等同于持久化执行队列。
- 触发：应用升级/崩溃/本机休眠中断执行；或服务已经接收POST但HTTP响应丢失，前端重新提交。
- 影响：旧job轮询会查不到；用户难以区分“没做”和“做完但没收到”。若早期画像/行为已写入而整轮尚未保存，再发有重复执行风险。多进程扩展后各自的账号互斥和配额也不能互相协调。
- 现有保护：本进程会拒绝同账号同时执行，任务错误脱敏，轮询本身不会再启动新一轮；对话和画像另有持久化。
- 建议：先以SQLite持久化任务/事件/outcome、账号+客户端请求ID唯一约束、执行租约、重启后可恢复状态；副作用记录使用同一幂等键。并非必须立即引入Redis或复杂分布式系统。
- 验收：在合成任务入队、画像提交后、结果回传前分别终止隔离worker；重启后状态可解释；重复提交同请求ID不重复执行副作用。双进程实验验证账号互斥，而非仅测试单进程线程锁。

### R2｜P1：模型参数可以覆盖服务端的定位上下文

- 证据：`src/agent/core.py:1520` 将登录身份/城市/定位组成 `tool_ctx`；`src/agent/tool_dispatcher.py:84` 只对user_id强制覆盖，对city/location使用 `kwargs.setdefault`。`:93` 直接调用工具，没有在此边界拒绝工具schema之外参数。`src/agent/tools/extended.py:442` 从kwargs读取location；`:470` 再做格式校验。
- 完整触发条件：一般建议进入ReAct，模型选择 `travel_planning`，并在JSON工具参数中额外给出location；公开工具schema本来只列origin/destination/mode，正常模型通常不会发额外字段，但调度器没有强制禁止。若传入的source、坐标系、数值等满足下一层格式验证，来源就可能被当作“当前位置”。这不代表所有正常导航都失效，也不是跨账号越权。
- 现有保护：user_id强制来自服务器；确定性导航显式传入浏览器位置；出行工具拒绝家地址由当前位置推断，且拒绝IP/默认城市作为精准起点；定位检查包含坐标系、数值、可选时间/精度。
- 合成验证：抽取当前 `dispatch_tool_call` AST，用无I/O假工具执行，证明身份未被覆盖，但city/location可以覆盖；抽取实际 `can_route_current_location` 和坐标校验函数，合成 `user_selected + GCJ02` 且省略时间/精度仍返回true。输出仅布尔值，不含用户坐标。
- 建议：将 `user_id`、经服务端解析的location、授权/来源/时间元数据置于独立不可模型赋值的execution context，工具业务参数严格JSON Schema验证并禁止额外参数；工具对“当前位置”只读可信context。用户显式选点和实时GPS应分别保留来源。
- 验收：模型伪造location/source/时间不能覆盖可信context；无有效授权位置时仍提示选点；用户输入具体地址/手动地图选点仍可正常规划。

### R3｜P1：实际 ReAct 工具调用没有统一执行截止时间和资源预算

- 证据：主调用为 `src/agent/tool_dispatcher.py:93` 的 `inst.execute(**kwargs)`；`src/agent/tools/executor.py:77` 的future超时器并未被此入口使用。`core.py:1631` 的max_steps=4限制模型循环轮次，不限制每轮tool_calls数量、工具总耗时或总费用。`:274` 对同一轮模型返回的工具逐个执行。
- 触发：插件/MCP/外部SDK遗漏或不遵守超时；一次返回过多工具；多轮模型重试累加。用户取消发生在阻塞工具内部时，取消回调要等下一次trace/delta边界才运行。
- 影响：占住worker和账号槽位，更多用户得到排队/繁忙；“已停止”可以先展示，但真实调用尚未结束或副作用已经发生。
- 现有保护：chat worker总量有界，不会因为重复取消释放后无限增殖；不少HTTP/LLM/地图适配器自身有超时；ReAct最多4轮；取消信号不会被普通except Exception吞掉。
- 建议：统一tool执行适配器，传递整轮deadline/cancel，限制每轮工具数量、单工具/总耗时/成本；I/O使用可取消超时，不能中止的高风险工具使用隔离进程或外部执行器。仅future.result(timeout)不能杀死底层线程，不能把它等同于真正取消。
- 验收：合成永不返回/超时/忽略取消的工具，确认用户状态、实际槽位、资源最终释放均符合约定；超过调用数量或整轮预算会终止并给解释，不继续无限排队。

### R4｜P1（条件性）：工具权限检查异常时放行，风险声明默认低

- 证据：`src/agent/tool_dispatcher.py:59` 到 `:67` 的权限检查被 `except Exception: pass` 包裹；`src/agent/tools/base.py:58` 默认risk="low"；`src/agent/tool_permission.py:56` 只阻止high风险，并未使用同文件 `is_confirmed` 将审批与本次参数绑定。
- 触发：工具权限模块导入/运行出现异常，或者新增带副作用工具遗漏risk声明。合成权限函数抛异常的纯AST探针证实工具仍执行并返回success；未证明生产现有权限模块正在故障，也未进行真实副作用测试。
- 影响：插件/MCP能力扩大时，工具层的安全边界不可靠；既有路由鉴权不能替代工具权限。
- 现有保护：公网路由登录与账号归属有效；明确声明high的工具在权限模块正常时会被拦截；当前插件文件来自受信任本地发布目录。
- 建议：权限检查失败默认拒绝；每个工具必须显式声明读/写、资源范围、风险、可并行性、是否需要确认；高风险审批绑定账号、工具、参数哈希、有效期和单次消费。未知插件默认不进入模型可用集合。
- 验收：权限模块导入错误、超时、返回异常结构和未知工具都拒绝；审批不允许换参数、换账号、重放；现有低风险查询工具继续可用。

### R5｜P1/P2：多套编排分支不等价，线上 ReAct 缺少统一任务/记忆注入

- 证据：`.env.prod`同时请求两开关，`core.py:924` 的ReAct早于 `:934` 的LangGraph；`main.py:112` 使用 LANGGRAPH_MODE 控制图内ReAct，与 USE_REACT 是两条不同链；`core.py:186` 的初始化提示也明确图分支功能不对等。`src/agent/tools/executor.py:187` 另有异步ToolDispatcher，但主ReAct使用 `src/agent/tool_dispatcher.py`。
- 具体缺口：`core.chat_react` 在 `core.py:1550` 至 `:1620` 装配确认画像/分域画像/Wiki/RAG和近期历史，但没有其他分支使用的 `task_prompt_message`、工作记忆快照或长期记忆召回。10月22日任务约束注入可见于能源 `core.py:1991`、普通回答 `:1181`、通用规划 `:2568`、行程 `:2741` 与图节点；不能把这些分支的验收推及所有ReAct回答。近期历史和Wiki仍能提供部分相关信息，故不是“完全无记忆”。
- 触发：维护者以为修改LangGraph节点/通用ToolExecutor便会影响线上主路径，或之后切换开关，绕过只在另一条链修复的行为。
- 影响：一般建议/问候走ReAct时，旧任务要求超出近期历史后可能遗漏，证据等级和召回策略也可能与其他分支不同；这是近期记忆体验不稳定的候选实际机制。架构图和测试说明也容易失真；开启框架不等于拥有全部框架能力。主任务另做纯隔离模型消息装配探针，本子报告未据静态差异宣称已量化遗忘率。
- 现有保护：确定性能源/取消/澄清先统一分流；近期上下文wrapper和账号入口已有统一部分；目前ReAct优先级固定，可据此推导实际调用。
- 建议：近期优先统一context pack，将任务约束、确认事实、推测、Wiki、工作/长期召回按等级装配到每个模型入口（P1）；再定义单一ExecutionMode及优先级，默认只有一个线上编排入口，统一工具/错误/记忆写入契约，实验实现放显式实验入口（P2）。无需为了“主流”强行全量迁移LangGraph。
- 验收：为每个保留模式跑相同用户可见合同：新会话、恢复、记忆、工具身份、取消、模型故障、画像提交；启动状态与运行轨迹能准确显示具体实现。

### R6｜P1（部署条件风险）：固定域名已经解决寻址，单机仍是可用性单点

- 证据：`scripts/public_server.py:463` 使用本机DATA_DIR与本机venv；`:707` 只启动一个loopback应用；固定named tunnel与应用共享当前电脑及网络；`:703` 多次应用失败后主管停止重启。state仅证明采集时running，不能证明全天SLA。
- 触发：本机睡眠/断电/网络或代理故障/磁盘满/主管退出，或应用多次失败。
- 影响：固定域名仍可解析，但服务不可达；进程内队列/缓存及上述worker任务丢失。单机SQLite本身不是缺陷，但当前组合不支持直接横向多副本。
- 现有保护：loopback不裸露，主管验证PID身份、探活与限制重启，隧道有恢复机制，已有备份/恢复材料；用户明确选择现阶段本机使用。
- 建议：当前阶段先做开机托管、睡眠策略说明、磁盘/worker/任务失败告警、定期恢复演练；迁云时再结合R1设计共享任务与数据。无需在这轮审计擅改系统电源/网络或迁云。
- 验收：断隧道与重启应用隔离演练，恢复后域名不变；隔离备份恢复能还原账号/画像/报告/知识索引；对用户诚实显示正在恢复，而非仅返回页面200。

## 四、其他边界，避免误称已发生漏洞

- 本地插件通过 `src/plugin_system/loader.py:118` 直接执行Python，与主应用同权限；register_tool允许覆盖同名工具（`:72`），插件路由默认auth_required=False（`:87`）。这是一种**受信任扩展机制**，不是沙箱。现在没有证据表明不受信任用户能上传插件；若将来提供插件市场/在线上传，则必须补权限边界和签名/审核，不可照搬当前信任模型。
- 报告 `src/server/routers/reports.py:139` 明确采用随机secret文件名的 capability URL：任何持链接的匿名用户可读，无默认到期/撤销流程。这是产品隐私策略风险，不是“可枚举所有报告”已被证实；已有路径穿越防护、no-store、no-referrer、登录用户跨账号检查。建议以后默认私有+显式分享、可撤销且有过期时间。
- `src/agent/core.py:1615` 把RAG文本作为system参考消息注入。仅靠提示词无法证明防住来源内容中的指令注入；本轮未做端到端攻击验证。结合R2/R4，后续应测试检索内容要求调用未授权工具/伪造来源的反例。
- 真异步HTTP或更多子Agent不是自动修复方案。当前线程+有限worker对内测有价值；应先把可靠性、工具边界、预算和评测补齐，再据实际负载选择ASGI或分布式worker。

## 五、本轮验证与限制

执行 `.venv/Scripts/python.exe .dev-run/probe_architecture_runtime_20261022.py`：6个布尔观察均按预期返回，分别验证服务器身份保持、模型覆盖location/city、权限异常仍执行及其成功结果、以及缺省时间/精度的合成选点通过校验。它是**行为探针**，不是“6项安全测试全部通过”；其中true表示缺口被复现。

未运行全量测试、生产负载、真实工具副作用、真实用户聊天或生产模型调用。未据此宣称有多少并发/QPS、是否曾被利用、何种云规模足够，亦未重复执行10月22日已完成的525项回归。部署状态保持原样；本报告只提出后续候选修复顺序。
