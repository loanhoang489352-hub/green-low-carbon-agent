# 开发操作与问题记录

用于记录毕设开发过程中的实现决策、缺陷/踩坑、优化、验证证据和未完成事项。每次修改代码、配置或文档后追加一条；避免记录密钥、用户原始对话、个人身份信息等敏感内容。

## 记录规范

每条记录写明日期、目标、改动文件、问题与根因、优化点、验证方式及结果、遗留风险。测试未运行时明确写“未运行”，不得把静态检查表述为功能验证。若某项结论来自已有评测，应记录评测样本、指标和证据文件。

## 记录

### OP-2026-10-21-PROFILE-CONTEXT：用户画像与上下文反馈调查

- **先行方案**：[只读范围](design/profile-context-incident-2026-10-21.md)。截图账户必要近期会话/画像只读，真实原文和数值不入研究资料；其余协作仅代码和合成样本。
- **已确认**：最近4轮人数已同步入主画像、家庭快照和Wiki，电费未提供；原始8条消息完整。事实同步、Wiki总结异步。抽取/当前slot/静态queue与UI刷新缺口、原目标不重放、多日行程误走定位工具均需修复，不能概括异步慢或缓存丢历史。
- **验证**：11条纯AST抽取观察、2队列观察、4条旅行解析观察、2项原版JS合成竞态反例；不当成修复后通过率。未模型调用、业务写入或发布。
- **设计与状态**：[综合修复稿](design/profile-context-repair-proposal-2026-10-21.md)、[完整记录](operations/profile-context-investigation-2026-10-21.md)。20题先导分片/规则/AI复核保留，待后续修订合并与用户审阅，未扩题或跑模型评测。

### OP-2026-10-15-RETRIEVAL-EVAL-JEV-DESIGN：先核实并设计，再由用户逐步敲定

- **范围**：依用户新要求先保存五项设计/学习资料，未凭旧概括授权实施模型/参数更改；[主方案](design/retrieval-evaluation-jev-learning-plan-2026-10-15.md)记录D1–D5待决策。
- **证据**：RAG实际L2+未归一向量及原始BM25融合；MiniLM128token与1200字符块不匹配，离线819块465超限；固定前200提示也可能丢失依据。旧检索集51题及多个历史报告存在，但未绑定本版且标签/预算/RAGAS装配有缺陷。Jev真实配置OpenRouter1.13/Choice路由active、排序off，官方Noul/Score未接，项目未训练Jev。
- **交付**：5份主/专项设计，涵盖真实参数、切块、评测及主流方法、一手低碳参考项目、Jev输入输出/训练/历史证据；[操作记录](operations/retrieval-evaluation-jev-design-review-2026-10-15.md)索引全部材料。合成协议例和风险推断均标明，不冒称实测。
- **验证/状态**：只读代码/配置/公共索引/旧结果与本地tokenizer检查；Jev4个完整JSON例解析。未跑模型质量对照、训练、应用套件、重建/入库或部署；等待用户确定首步评测设计，不宣称优化已完成。

### OP-2026-10-15-TLS-KB：TLS出口归因与公共知识组织调查

- **先设计**：[TLS与KB核查方案](design/tls-and-kb-investigation-2026-10-15.md)，限定只读生产和有限公开探测，逐步追加TLS版本/真实IP/单socket接口对照，不改系统网络。
- **定位**：三个政府页面HTTPX默认/无环境均EOF，curl握手失败，匿名Edge关闭连接；同一公开IP/原SNI/证书验证，诊断socket选择WLAN全部200，FlClash路径EOF或超时。定位到TUN所经出口，未细分节点/规则或源站出口限制；不是这两个当前目标的证书过期。
- **知识审计**：4自动文章+2低频源，公共71MD/819块，1200/150标题后切分，真实MiniLM384/持久Chroma/BM25；公共库未使用主题LLM Wiki，画像Wiki独立。已发现旧数值冲突、导航污染及家庭节能解释的独立KG为空。
- **验证与边界**：网络JSON、只读探针和哈希归档；未跑应用套件、未补抓入库、未改运行时或发布。TLS/日历调度修复、治理/扩源、KG消费接线和真实rerank验证均尚未完成。详见[综合分析](operations/tls-and-kb-analysis-2026-10-15.md)及其关联专项文档。

### OP-2026-10-15-WIKI-MULTITURN：画像Wiki、多轮修复与长期留痕

- **先设计**：读取近期5个会话作脱敏诊断，记录必要证据哈希；查阅Anthropic上下文工程、Lost in the Middle论文、LangChain消息裁剪官方资料，先保存多轮方案和并发方案，再实施。资料与本项目工程推断分开，历史反例不直接当现版失败率。
- **实现**：SQLite确认事实+专用Obsidian可打开的分域Wiki，受控人工更正、后台带引用总结、本人检索与UI；统一历史配额、完整上下文缓存、报告来源续接、问卷暂停/取消、严格槽位回答；画像写入短事务，防旧快照覆盖新事实；隔离当前账号分类模型。
- **验证**：最终联合回归480项中477通过、3项真实Jev opt-in跳过；隔离Edge验证新会话/历史选择、反馈笔记、身份竞态和Wiki手机/桌面交互。真实MiniMax-M3合成资料总结成功，1个合成多轮预算更正案例通过；这些不等于大样本语义准确率或论文显著性结果。
- **发布**：34个明确文件与专用Wiki配置按备份/哈希清单更新，仅重启所属应用。固定入口 https://greenagent.top/?v=20261015.1 公网200且已连接；Wiki匿名本人接口401、静态仓库路径404、无页面异常，隧道身份与生产密钥配置哈希保持。后台总结部分排队/拒绝/不可用，均展示真实状态。
- **长期约束**：AGENTS.md、项目常驻规则与docs/PROJECT_MEMORY.md持久化“先文档后操作，保留论文可复核材料”。早期有操作总日志/专题设计但不能保证全量；应用短期历史仍7天TTL，不能把它当永久论文档案。
- **完整记录与边界**：[联合实施及发布记录](operations/wiki-and-multiturn-update-2026-10-15.md)；[多轮方案](design/multiturn-conversation-repair-2026-10-15.md)；[Wiki方案](design/profile-llm-wiki-implementation.md)。备份和回执在完整记录中，未发布个人原始聊天、位置或密钥。

### OP-2026-10-07-001：开发/生产数据目录隔离

- **目标**：避免本地开发实例与生产容器读写同一份 SQLite、ChromaDB 和用户数据。
- **改动**：增加 `DATA_DIR` 路径覆盖；本地 `.env` 与 `.env.example` 指向 `data-dev/`；生产 Docker Compose 将主机 `data-prod/` 挂载到容器 `/app/data`；把运行时数据库、RAG 索引、报告和相关存储模块的默认路径改为跟随统一 `DATA_DIR`；更新 `.gitignore`、README 与部署手册。
- **踩坑/根因**：最初只改统一路径和 Compose 卷并不足够。搜索发现账号、反馈、长期记忆、宠物、画像、RAG、LLM 追踪等模块仍有写死到项目根目录 `data/` 的路径；这些路径会绕过新隔离设置。已将发现的运行时路径统一到 `DATA_DIR`。旧代码在未设置变量时仍使用项目根目录 `data/`，以保持旧部署兼容。
- **优化点**：用一个环境变量统一切换整组运行时数据，避免只隔离主数据库却遗漏向量库或次级数据库；生产和开发的数据目录分别忽略入 Git；删除部署手册中默认把开发数据复制到生产的步骤，减少误带测试数据的风险。
- **验证**：修改文件通过 `py_compile`；路径解析检查输出本地目录 `D:\green-agent\data-dev`；`git diff --check` 无空白错误。编译时出现 `src/llm/tracker.py` 既有的 `return` 位于 `finally` 警告。
- **未验证/风险**：未启动 Web 服务、未启动 Docker 生产容器、未运行测试套件；未做真实环境的数据迁移演练。生产目录首次启动为空，既有线上数据需由运维显式备份/迁移，不能直接假定已有数据位于 `data-prod/`。

### OP-2026-10-07-002：操作日志机制建立与 Jev 使用情况核查

- **目标**：建立可供毕设复盘的持续开发记录，并确认当前 Jev 的实际接入范围。
- **改动**：新增本操作日志及记录规范；核查本地配置、Jev 路由调用点、节能行动排序入口和已有基准评测文档。
- **发现**：本地 `.env` 将 `JEV_ROUTING_MODE` 配为 `active`，配置了 OpenRouter 提供方、Jev Decisions 模型名及对应凭据（日志不记录密钥值）。`Router._model()` 会在确定性状态机/规则判断之后调用 `agent.routing.jev.propose()`；因此只对进入该路由阶段的需求分类启用 Jev，并非所有用户消息都必然调用 Jev。`JEV_ENERGY_RANKING_MODE` 未配置，`jev_ranker.rank_actions()` 默认 `off`，所以家庭节能行动重排当前默认关闭。
- **评测证据与限制**：`docs/JEV_BENCHMARK.md` 记载 2026-09-29 的 48 条样例、两种模式、两次重复共 192 次路由评测。新增样例准确率从 86.7% 到 90.0%（+3.3 个百分点）；配对显著性检验 `p=1.0`，未达到预设提升门槛；路由 P95 延迟从 1205ms 增至 1401ms。该结果支持“有局部改善，但未证实总体显著提升”，不支持宣称 Jev 已全面提升 Agent。
- **验证方式**：静态检查本地 `.env` 中相关非密钥配置；追踪 `Router._model()` → `propose()` 与节能 `rank_actions()` 调用；核对已有基准报告。未发起 Jev/OpenRouter 在线请求。
- **遗留事项**：当前结论针对本地开发配置。生产环境是否启用 Jev 需单独检查线上 `.env.prod`/容器环境变量及调用日志；不要仅凭本地 `.env` 推断线上状态。

### OP-2026-10-07-003：本地开发环境启用 LangGraph

- **目标**：按开发者决定，在本地启动时启用 LangGraph 分支。
- **改动**：将本地忽略文件 `.env` 中的 `USE_LANGGRAPH` 设置为 `true`；没有改动生产环境配置。
- **踩坑/边界**：该配置在进程启动时读取，已运行的服务不会热切换，需重启后生效。`GreenAgent` 初始化会构造 LangGraph agent，但仓库代码明确注明 LangGraph 分支与 `chat_enhanced` 还未功能对等，因此开启开关不等同于所有增强聊天功能都已迁移。
- **优化点**：只更改本机开发开关，保留生产环境独立设置；避免因配置开关而误认为两种 Agent 实现已经完成等价验证。
- **验证**：读取配置行确认 `USE_LANGGRAPH=true`。未重启服务、未发起聊天请求、未运行测试，尚未验证运行时行为。
- **遗留事项**：重启本地服务后应分别验证基础聊天与增强聊天路由，记录 LangGraph 实际覆盖范围及差异。

### OP-2026-10-07-004：增加 Codex 本地服务控制命令

- **目标**：让 Codex 能在当前工作区安全地启动、查看、读日志和停止本地开发服务。
- **改动**：新增 `scripts/dev_server.py` 的 `start/status/logs/stop` 命令；增加 Makefile 快捷目标；更新 README；将 `.dev-run/` 加入 `.gitignore`。启动器读取本地 `.env`，优先使用仓库 `.venv` Python，在后台启动服务，等待 `/api/ready`；记录服务 PID、端口与入口路径。停止前核对 PID 对应的命令行，只发送 Windows `CTRL_BREAK_EVENT`（或 POSIX `SIGTERM`），等待优雅退出；超时保留进程并提示查看日志，不自动强杀。
- **踩坑/根因**：原 `make stop` 根据 8000 端口查找并强杀进程，可能误停其他项目服务；改为仅停止本控制器登记且验证归属的服务。单看 PID 也不够安全，因为 PID 可能失效或被系统复用，因此同时校验入口脚本命令行。
- **优化点**：将开发服务控制状态和日志放在被忽略的 `.dev-run/`，不污染生产数据目录；启动检查端口冲突并拒绝接管未知进程；提供 ready 状态检查和最近日志查看，Codex 可以用明确命令完成开发生命周期管理。
- **验证**：`scripts/dev_server.py` 通过 `py_compile`；`git diff --check` 无空白错误。未启动或停止服务，未运行自动化测试，因此 Windows 控制台信号和端到端优雅关闭仍待实机验证。
- **遗留事项**：首次使用建议执行 `dev-start` 后查询 `dev-status`，再执行 `dev-stop` 并确认日志出现优雅关闭；若 CTRL_BREAK_EVENT 在当前终端宿主不生效，进程会保留，需根据日志排查，不会被脚本强制终止。

### OP-2026-10-07-005：重启开发服务并建立内测测试矩阵

- **目标**：重新启动本地 Green Agent，验证当前可用性，并为后续效果优化设计覆盖正常、边界、异常的可复现实验用例。
- **改动**：新增 `docs/INTERNAL_BETA_TEST_PLAN.md`，包含本轮冒烟证据、24 个功能/边界/异常用例、执行规范、指标定义和内测放行门槛；修改 `scripts/dev_server.py`，为受限 Windows 环境加入进程身份校验 fallback；启动本机开发服务（PID 26828，端口 8000，开发数据目录 `data-dev/`）。
- **踩坑/根因**：服务此前不在端口 8000 监听，因此本次是从停止状态启动，而非停止后再启动。服务启动后，开发控制脚本的 `status` 命令因当前 Windows 进程命令行不可读取而报告 PID 不匹配；直接读取进程信息也被拒绝。检查发现 `Get-Process` 可读取可执行路径和启动时间，因此控制器改为命令行不可读时必须同时匹配可执行路径和记录的启动时间（10 秒窗口）；身份不匹配仍拒绝发信号。
- **优化点**：把测试设计拆为 P0/P1，并要求对生成式输出区分 Provider 成功与 Mock 回退；对 RAG 引用、越权、跨账号会话、超限请求、速率限制、时延和故障降级分别留证，适用于毕设中的系统验证与后续迭代对照。
- **验证**：服务启动器报告 ready；`GET /api/ready` 为 200；启动后立即检查 `/api/health` 为 ok，但 vector store 尚未初始化；等待初始化后再次检查为 `ChromaStore`、763 条记录，accounts/profiles DB 与 scheduler 正常。匿名问候接口返回 200/greeting；空消息返回 400/BAD_REQUEST；未登录增强聊天返回 401/UNAUTHORIZED。指标显示本轮 2 次模型调用中 DeepSeek 失败 1 次，原因 `APIConnectionError: Connection error`，MockLLM 成功兜底 1 次；`/api/chat` 端到端记录约 28.9 秒。向量库成功加载仍不代表检索质量已验证。控制器修改后 `py_compile` 通过，`dev_server.py status` 已确认 PID 26828 的服务 ready。没有运行完整测试矩阵或负载测试。
- **遗留风险**：当前仅适合开发者在开发环境受控验证；真实 Provider 连接、Mock 回退的用户侧提示、RAG 检索质量、LangGraph 功能等价和完整数据隔离还需要专门验证。真实用户内测须满足测试计划中的 P0 安全门槛及质量/时延门槛。服务本次已启动并保持运行，控制器可查询状态；尚未用控制器停止它，以满足本次保持服务可用的目标。

### OP-2026-10-07-006：定位 DeepSeek 连接失败并让 Mock 兜底对用户可见

- **目标**：定位内测冒烟中 DeepSeek `APIConnectionError: Connection error` 的根因，并消除"模型失败时静默回退 Mock、用户误把兜底内容当真实回答"的风险。
- **改动**：`.env` 的 `API_MODEL` 由 `deepseek-reasoner` 改为 `deepseek-chat`；`src/agent/response.py` 的 `ResponseGenerator.generate_with_llm` 在 `response.error` 非空且 content 非空时，给返回内容前置"已回退到离线测试回复"的明确提示。
- **踩坑/根因**：18:25 的 `APIConnectionError` 是一次临时网络/代理抖动，非代码/key/openai 版本问题。服务于 18:24:17 用系统 Python（`C:\Python314\python.exe`）启动，约 90 秒后首次 DeepSeek 调用赶上本地 TUN 代理短暂不可用（`api.deepseek.com` 被劫持解析为假 IP `198.18.0.46`），重试 2 次（1s/2s 退避）仍快速连不上，于是静默回退 Mock。19:33 复测时 curl、系统 Python（openai 2.30.0）、venv（openai 3.3.1）均连通并正常返回，证明是已恢复的临时故障。`deepseek-reasoner` 为慢速推理模型且短回复时 `content` 为空（答案进 `reasoning_content`），是 28.9s 高延迟与可能空答案的来源之一。
- **优化点**：只在前述"error 已置 + content 非空"的精确条件下加提示，普通 Mock（LLM_MOCK 显式开启）与真实 LLM 路径不受影响；避免在配置类错误（content 为空）时误触发。
- **验证**：`py_compile` 通过；`git diff --check` 无空白错误；`pytest tests/test_p6s13_llm_brain_wiring.py tests/test_llm_contract.py` 15 passed。
- **未验证/风险**：未重启运行中的服务（PID 23580 仍跑旧代码 + `deepseek-reasoner`），改动需重启才生效；Mock 兜底提示未做真实断网端到端演练；`deepseek-chat` 尚未在真实请求下验证响应质量。

### OP-2026-10-07-007：切换到 nssm 作为唯一服务入口

- **目标**：把 GreenAgent 从 dev_server 临时进程切换到 nssm Windows 服务，实现开机自启 + 崩溃拉起，为内测部署做准备。
- **改动**：停掉 dev_server 进程树（PID 26828→23580→两个 MCP 子服务）释放 8000；`nssm set GreenAgent Application` 由系统 Python `C:\Python314\python.exe` 改为 `.venv\Scripts\python.exe`；`AppEnvironmentExtra` 移除系统 Python 的 user site-packages，仅保留 `PYTHONPATH=D:\green-agent\src` + `ENV=development` 等；重启服务。
- **踩坑/根因**：nssm 服务此前处于 `SERVICE_PAUSED` 无法启动，根因是它配置的系统 Python 缺 `langgraph` 模块——`USE_LANGGRAPH=true` 时 `from langgraph.graph import add_messages` 抛 `ModuleNotFoundError`，main.py 启动即崩，nssm 将服务置 Paused；dev_server 能跑是因为它用 `.venv`（含 langgraph）。此外 nssm 改配置/启停需管理员权限，直接 `nssm restart` 报"拒绝访问"，需 UAC 提权执行。
- **优化点**：用一个批处理 + `Start-Process -Verb RunAs` 提权一次性完成"改 Application → 改环境变量 → 重启"三步；服务仍以 LocalSystem 运行，DeepSeek 走系统级 TUN 代理不受影响。
- **验证**：`nssm status` = SERVICE_RUNNING，端口 8000 由新进程监听；`/api/ready` 200、`/api/health` ok（accounts/user_profiles DB、scheduler 7 jobs）；`POST /api/chat` 真实调用 DeepSeek 成功（`by_provider.deepseek: success_calls=1, error_rate=0.0`，`avg_latency_ms≈3437ms`，对比此前 28.9s），响应无 Mock 兜底提示。
- **未验证/风险**：nssm 以 LocalSystem 运行，内测前建议改为低权限账号；开机自启时若 TUN 代理未就绪，DeepSeek 仍可能失败回退 Mock（已有用户可见提示兜底）；RAG/向量库后台初始化时序未在本轮等待确认；"碳交易"被答成"低碳生活"的意图/回答质量偏差待后续评测。

### OP-2026-10-07-008：澄清「碳交易→碳足迹」偏差 + 局域网防火墙放行

- **目标**：① 定位内测冒烟中「碳交易」查询被答成「碳足迹」、`intent=unknown` 的根因；② 放行 8000 端口以便把链接分享给局域网同事内测。
- **改动**：无代码改动。新增 Windows 防火墙入站规则 `GreenAgent Port 8000 (LAN)`（`dir=in action=allow protocol=TCP localport=8000 remoteip=10.61.0.0/16 profile=any`）；删除两个临时诊断脚本（`_diag_retrieval.py`、`_diag_live.py`）。
- **踩坑/根因（重要）**：此前用 Git Bash 的 `curl -d '{"message":"什么是碳交易"}'` 复现时，shell 把中文按 **GBK** 编码，服务端 `_read_body` 用 `.decode("utf-8", errors="replace")` 解成乱码（`ʲô��̼����`），意图识别判 `unknown`、RAG 拿乱码 query，早期叠加 RAG 未初始化即回退到「碳足迹」兜底。用 Python `urllib`（保证 UTF-8）复测同请求，`intent=knowledge_query`、`knowledge_refs=中国碳排放交易网`、回答正确讲碳交易；venv 内完整跑 `GreenAgent.chat("什么是碳交易")` 同样正确。**结论：意图识别 / RAG / LLM 链路无 bug，是测试方式（GBK 编码）与 RAG 启动时序叠加造成。**
- **优化点**：防火墙规则把来源限制在局域网网段 `10.61.0.0/16`，避免对整网/外网敞开；Profile=any 保证在「公用网络」分类下也生效。
- **验证**：`Get-NetFirewallRule` 确认 Allow/Inbound/TCP/8000/RemoteIP 10.61.0.0/255.255.0.0；`http://10.61.14.236:8000/api/ready` 返回 `{"ready": true}`；netstat 确认监听 `0.0.0.0:8000`。
- **遗留风险**：`/api/chat` 匿名可用，同一 `10.61.0.0/16` 网段的人都能调用并消耗 DeepSeek 额度；正式给同事内测前应先确认邀请码/鉴权门槛（测试计划 P0 安全项）已生效。测中文接口应改用 Python/前端，避免 Git Bash curl 的 GBK 编码坑。

### OP-2026-10-07-009：内测门禁落地——邀请码注册 + 登录才能聊天 + 每人各自 key

- **目标**：响应「要输入邀请码」，在给局域网同事内测前把匿名可调用的 `/api/chat` 收口为「账号登录门禁」，并让每个账号使用自己的 LLM key，避免匿名烧共享服务端 token。
- **改动**：
  - `src/server/routers/chat.py`：`/api/chat` 由 `auth_required=False` 改为 `True`（其余聊天端点本已 `True`），注释说明内测门禁理由。
  - `src/auth/account_manager.py`：新增 `_migrate_accounts_table()` 幂等迁移（旧 `accounts` 表主键为 `id` 时重建为 `account_id` 主键），在 `_init_database()` 建表后调用；`register()` 的邀请码/开关校验逻辑为既有 P17 代码，本次仅补齐迁移。
  - `web/index.html`：`sendMessage` 在空消息校验后加未登录门禁（`!sessionId || !accountId` → 弹登录框），前端注册表单本已含 `reg-invite-code` 字段。
  - `tests/`：更新 3 个断言「聊天匿名可用」的过期测试（`test_p6s14_chat_anon_auth.py` 重写为断言 401 + 路由 `auth_required=True`；`test_e2e_real_auth.py::test_basic_chat_remains_public` → `test_basic_chat_requires_auth`；`test_p6s8_policy_limit.py::test_chat_routes_auth_split` 的 `/api/chat` 断言由 `False` 改 `True`）；为两个 live-server 测试（`test_p6s15_tools_skills.py`、`test_p6s22_geolocation.py`）的注册 helper 加从 `.env` 读 `INVITE_CODE` 的 `_invite_code()`；`test_p6p2_web_e2e_ext.py` 的自起 server 环境显式置 `INVITE_CODE=""`（门禁由 `test_registration_gating.py` 单独测，E2E 走 UI 流程）。
- **踩坑/根因**：① 聊天带 token 首次测 500，`data-dev/logs/app.log` 栈显示 `ModuleNotFoundError: No module named 'cryptography'`（`llm.user_keys` 顶部 `from cryptography.fernet import Fernet` 触发）；`requirements.txt` 第 22 行本有 `cryptography>=42.0.0`，是 venv 漏装，`pip install cryptography`（装到 50.0.2）解决。② 注册报 `no such column: account_id`，根因是 `data-dev/accounts.db` 是旧 `accounts` 表（主键 `id`），SQLite `CREATE TABLE IF NOT EXISTS` 不会迁移既有表；补 `_migrate_accounts_table` 并手工重建空表。
- **优化点**：登录用户无自己的 key 时由 `_prepare_llm_context` 明确返 403（`FORBIDDEN`）「请先在设置里配置你自己的 LLM API key」，而非静默落到共享 key——把「每人各自 key」的约束直接暴露给用户；匿名/游客保持走全局（owner 或 mock）行为。
- **验证（真实服务）**：`/api/chat` 匿名 → 401 `UNAUTHORIZED`；注册带错误/缺失邀请码 → 400「邀请码错误」、正确邀请码 → 200 + `account_id`；登录 → 200 + `session_id`；带 token 聊天（无 key 用户）→ 403 `FORBIDDEN`；单元测试 `test_registration_gating.py` + 5 个路由鉴权用例 8 passed；`test_p6s14_chat_anon_auth.py` 打 live-server 8 passed（22.8s）。
- **遗留风险**：`_migrate_accounts_table` 代码改动保存在磁盘，但运行中的 nssm 服务启动早于该改动，尚未加载（不影响当前 data-dev，因 DB 已迁移；下次重启自动生效且幂等）；生产目录 `data-prod/accounts.db` 若为旧 schema，首次连新代码时会自动迁移。邀请码明文存于 `.env`，属灰度内测临时门禁，非正式鉴权方案。

### OP-2026-10-07-010：修复账号引导反复弹窗与保存失败

- **目标**：完成或跳过引导后不再在登录/刷新时自动提示，跳过时保留账号身份，并确保问卷真实保存成功后才显示完成。
- **改动**：`web/index.html` 登录及会话恢复后读取账号引导状态；新增画像页手动设置入口；逐题提交携带 token 且保存失败保留当前步骤；完成页确认服务端完成标志，取消重复注册/匿名 ID 回退。`src/agent/core.py` 与 `src/user_profile/user_profile.py` 增加持久化 `onboarding_dismissed`，跳过与完成保持不同语义；按最后一道题判断完成，保留已收集的环保兴趣/知识及行为阶段。`src/server/routers/onboarding.py` 状态与跳过接口按登录 token 解析账号身份，新增鉴权的 `/api/onboarding/skip`；更新 `docs/API.md`。
- **踩坑/根因**：登录处理无条件调用弹窗；跳过仅隐藏且把登录用户 ID 改成匿名 ID；逐题提交缺鉴权头，401 后页面仍前进。进一步检查发现题号实际为 1–8，旧完成条件在第 7 题就置 completed，并仅用 basic_info 重建画像，清空已填写兴趣/知识；本次修复完成判断和字段写入。
- **优化点**：跳过选择保存在账号画像，跨浏览器/设备生效；按 token 身份忽略 body 中其他 user_id，防跨账号读写；异步请求返回时核对当前会话，减少切换账号后旧响应影响页面；旧画像没有 dismissed 字段时默认 false，无需数据库结构迁移。
- **保存可靠性**：后端检查答案、进度和完成标志的每次数据库写入结果；写入失败明确返回失败，开始/跳过写入失败抛异常，避免前端收到虚假的成功状态。
- **验证**：`pytest tests/test_onboarding_account_state.py tests/test_bug9_onboarding_aggressive.py -q -p no:cacheprovider --basetemp <工作区唯一临时目录>` 为 **20 passed**；`node tests/onboarding_ui_regression.cjs` 为 **12 场景通过**且页面内联脚本全部通过语法编译。后端使用临时 SQLite 数据和独立 HTTP 端口验证跳过持久化、账号隔离、401、完成边界、画像字段保留及模拟写入失败；前端执行实际页面函数，覆盖登录/会话恢复、跳过、保存失败、旧异步响应和完成判断。Python 编译及 diff 空白检查通过。运行服务重载待执行。
- **验证踩坑**：系统 pytest 临时目录访问被拒绝，改用 `.dev-run/` 内唯一临时目录且关闭 pytest 缓存；HTML 中 CSS 注释含 `<script>` 字面量，测试提取器误认作脚本标签，改为按行首标签提取；HTTP fixture 最初设置了服务不使用的类属性，导致 404，改为替换实际 `server.app.get_registry`。这些初次失败为测试设施问题，修正后重跑通过。
- **服务加载状态**：准备了 `.dev-run/reload-onboarding-service.ps1`，仅重启指定 `GreenAgent` 服务并写结果标志。受限沙箱首次发起 UAC 报进程初始化错误，获工具提权后再次发起，Windows 最终返回“操作已被用户取消”。未执行服务重启；服务仍为 Running，在线新 `/api/onboarding/skip` 返回 404，说明旧后端尚未加载新路由。需管理员 PowerShell 执行 `Restart-Service -Name GreenAgent` 后再次确认 ready 和新接口匿名 401。本次未做真实浏览器端到端验证或修改真实账号的引导选择。
- **后续复核（账号画像问答）**：再次检查本机服务，`/api/ready` 为 200/ready，新 `/api/onboarding/skip` 匿名请求已为 401（此前 404），确认新路由已加载；本轮没有再次执行重启。只读查询 `data-dev/` 确认 `rdkzqd` 存在账号画像关联及持久化画像，环保兴趣有 3 项，基础信息尚为空，completed/dismissed 均 false、step 为 0。登录恢复该关联 user_id，画像页携带 token 读取当前账号个性化上下文；“已有画像”与“问卷已完成”是不同状态，因此可以读取现有画像但仍可能提示首次设置。最初查询错误地从 accounts 表直接取 user_id，按实际 account_profiles 关联表纠正后成功；没有写入真实用户数据。
- **边界**：不把已有账号直接标为已完成或已跳过；尚未设置的账号首次仍会显示欢迎页，用户完成或点击跳过后保存选择。

### OP-2026-10-07-011：老账号登录直接加载画像，欢迎弹窗仅用于首次登录

- **目标**：解决 `rdkzqd` 已有关联画像却仍被欢迎弹窗挡住的问题；登录及会话恢复直接加载已有画像，画像页保留手动设置入口。
- **踩坑/根因**：OP-010 修复了完成/跳过持久化，但自动提示仍只判断问卷 completed/dismissed，未区分新老账号。用户已有画像不等于问卷已完成，这个条件让未填问卷的老账号继续被提示。仅以“画像记录存在”判断新老也不可靠，因为新账号首次登录就会自动创建默认画像。
- **改动**：`AccountManager.login` 读取登录前 `last_login`，返回 `first_login`；登录 API 透传标志，无新数据库列。`syncOnboardingState(allowAutomatic=false)` 默认不自动提示，只有登录响应明确 `first_login=true` 且问卷未完成、未跳过才自动提示。老服务缺该字段时默认不弹窗。登录及会话恢复后主动 `loadProfile`，画像请求返回时校验会话，防旧账号的异步响应覆盖新账号页面。更新 API 文档与回归用例。
- **优化点**：新老账号判断来自账号持久化登录记录，跨浏览器/设备一致；不强制把老账号问卷标为已完成或已跳过，真实问卷状态继续用于毕设数据；设置仍可由画像页主动打开。
- **验证**：后端目标回归 **24 passed**，前端实际函数 **18 场景通过**（含老账号未填问卷不弹、首次登录提示、旧服务缺字段不弹、刷新直接加载、手动入口可用）；Python 编译与 diff 空白检查通过。只读查询确认 `rdkzqd` 已有 last_login 与画像关联；实际本机 `/` 返回内容与更新后的工作区 HTML 一致，包含新首次登录条件，`/api/ready` 为 ready。因此当前老账号弹窗修复已由网页生效，用户需要刷新已打开的旧页面。未改真实账号画像字段或借用其 token 发请求。
- **运行加载**：网页由服务每次从磁盘读取，新前端已生效；通过 Windows 管理员提权执行指定 GreenAgent 服务重启，结果标志 `SUCCESS status=Running time=2026-10-07T21:52:11.7108001+08:00`。重启后再次确认服务 Running、`/api/ready` 为 ready，后端新增 `first_login` 返回逻辑已随新进程加载。本轮没有真实账号密码，因此未代替用户执行真实登录；用户刷新页面即可由会话恢复读取已有画像。
- **局域网网址复核**：直接访问 `http://10.61.14.236:8000/`（禁用诊断请求代理），网页为 200，内容与最新工作区 HTML 及本机回环地址完全一致，含首次登录弹窗限制；该地址 `/api/ready` 同样为 ready。本机请求确认网址可用，未从另一台电脑验证网络连通性；PowerShell 网卡查询未返回结果，不据此判断 IP 已变更。

### OP-2026-10-07-012：修复重复澄清、短期上下文断链与执行过程缺失

- **目标**：针对用户截图“请求按画像给出家庭节能策略 → 反复询问知识/方案”的失败案例，修复语义路由和连续对话，并提供实际执行事件的实时展示。
- **根因**：规划关键词缺“给出/策略”，明确规划请求仍先进入模型分类，失败后落到澄清；澄清后的短回答未关联上一轮领域。增强聊天只有普通分支调用 `_save_conversation`，澄清/节能/ReAct 等早返没有统一落 STM；ReAct 和节能模型适配器未传入历史。节能另建 Trace 后被外层覆盖；ReAct 的工具轨迹循环结束才记录；前端逐条追加 running/done，不能更新同一步状态且展示内部路由字段。
- **改动**：补明确规划规则及澄清答复续接；增强聊天增加统一入口，所有成功分支持久化原始用户问题/最终回答，统一读取最近五轮并按 token 预算压缩，ReAct/节能模型输入加入角色消息；已有 dialogue_state 的早返历史可迁入 STM。持久元数据记录 owner，服务重启后按账号恢复最近会话并拒绝复用他人会话。普通回答缓存纳入上下文，避免相同短问题命中另一段对话的旧答案；修正工作记忆注入时未定义的 user_id。节能使用传入的实时 Trace，缺信息只问必要字段；工具循环实时发出模型/工具/校验状态，轨迹增加稳定 id；前端同一 id 更新行、显示中文摘要与完成/失败状态，面板名为“执行过程”。
- **透明度原则**：展示真实读取、检索、工具调用、生成及结果校验的状态和摘要；不通过编造模型推理文本营造过程感。已有原始模型 reasoning 字段继续保留在内部工具循环结果，聊天面板改为展示执行事件。
- **验证及踩坑**：新隔离回归覆盖截图原句、澄清后选择方案、实际 ReAct/节能/普通回答模型输入、重复相同轮次仍落库、服务重启恢复、跨账号拒绝和工具事件实时性。初次整合元数据提前写 owner，遗漏 message_count 导致 KeyError，补完整初始元数据后新回归全过。Jev 原测试使用了新增确定性规划规则能直接处理的句子，改用含糊语句继续验证 shadow/低置信回退；节能旧 fixture 缺账单却期待完整方案，补合成账单，使其满足既有 GUARD_ZERO_USAGE，不放宽守卫。另发现两项旧 live ReAct 测试匿名请求期待 200，当前鉴权门禁正确返回 401；后续回归将明确仅选择相关单元测试，不把这两项作为模型效果证据。
- **追加发现与改进**：合成双轮实验“请记住预算123元 → 我刚才的预算是多少，怎样影响节能建议”进一步暴露两个缺陷：“这个测试家庭”被宽泛指代规则误判为缺背景，追问中出现“节能建议”被误派规划。增加历史追问/记忆指令优先规则，收窄无背景指代澄清；同时保留现有活动任务和待填字段。提供商连接失败时 ReAct 直接显示 Mock 的步行/环保袋模板，修复为余额/密钥/额度/网络等明确失败提示，并丢弃无关 Mock 内容；节能分支模型解释失败也标明规则方案及原因。新测试覆盖这些失败路径与 SSE 路由在模型返回之前已经发出 running 事件，验证 body 中冒用其他 user_id 不改变会话身份。
- **真实模型检查**：独立 DATA_DIR 的合成数据实验已执行，不读取真实用户 token，不改真实画像。受限沙箱请求首次返回 APIConnectionError；允许联网重试后 DeepSeek 返回 HTTP 402 / Insufficient Balance。实际模型未成功生成回答，因此本轮不能宣称真实回答质量或“预算123元”在线召回通过。测试凭据来自本地配置，不据此推断 rdkzqd 的个人密钥也余额不足。报告位于忽略目录 `.dev-run/chat-live-20261007-223123/result.json`。单独使用 GreenAgent 的测试脚本初版缺少 household_profiles 建表，补调用 init_all_schemas 后消除该测试环境缺陷。
- **验证**：定向回归与运行时加载结果将在下方记录；新回归使用临时数据库及合成账号，包含模型输入、所有早返持久化、账号归属、重启恢复、状态更新与失败透明度。增加失败元信息时遇到旧 SimpleNamespace fixture 缺 personalization_info，入口改用 getattr 兼容。真实用户问卷和画像未被直接标记完成或改写。
- **最终回归**：`pytest tests/test_chat_context_trace.py tests/test_understanding.py tests/test_energy_personalization.py tests/test_p6s13_llm_brain_wiring.py tests/test_p6s17_react_agent.py tests/test_llm_contract.py tests/test_memory_singleton.py -q -k 'not endpoint' -p no:cacheprovider` 为 **166 passed / 3 skipped / 2 deselected**。其中新上下文/轨迹回归 23 项通过；3 项是未启用的在线 Jev 检查；2 项为上述未适配登录门禁的旧 live endpoint 测试。`node tests/chat_trace_ui_regression.cjs` 通过实时行更新、结束状态、摘要和 HTML 转义；`node tests/onboarding_ui_regression.cjs` 18 场景通过且内联脚本编译通过。修改 Python 文件通过 py_compile，目标 diff 空白检查通过。未执行全仓回归、浏览器真实账号端到端或负载测试。
- **运行加载**：管理员权限重启指定 `GreenAgent` NSSM 服务，记录 `SUCCESS status=Running time=2026-10-07T22:39:57.8916341+08:00`。随后服务为 Running，回环及 `http://10.61.14.236:8000/` 的首页均 200，HTML 与工作区文件完全一致且含新实时执行面板；两个地址 `/api/ready` 与 `/api/health` 均 200，DB 和 scheduler 正常，重启后模型指标为 0。检查时向量库尚未配置/初始化，不能把健康接口 200 当作检索质量已验证。
- **交付与限制**：用户 Ctrl+F5 刷新原局域网网址后使用新前端。近期消息最多五轮，较长消息受 1600 token 历史预算裁剪；本轮修复的是上下文传递和持久化链路，不声称模型永远记住所有内容。已有画像若缺家庭人数/设备/账单，将询问具体缺失字段；不会用默认值冒充用户资料。真实模型仍需可用密钥和余额才能完成效果复测，当前不满足“已通过真实多轮效果验收”的结论。

### OP-2026-10-08-001：启动请求与服务可访问性确认

- **目标**：按用户要求启动绿色低碳智能体。
- **执行**：查询指定 NSSM 服务 GreenAgent，状态为 Running、启动类型 Automatic；服务已经运行，本轮保持现有进程。
- **验证**：本机 http://127.0.0.1:8000/ 和局域网 http://10.61.14.236:8000/ 首页均返回 HTTP 200；两个地址 /api/ready 均返回 HTTP 200、ready=true。
- **踩坑/处理**：普通命令执行工具初始化失败（setup refresh had errors），改用获准的提升权限执行完成只读状态和 HTTP 检查。没有修改服务配置或业务代码。
- **边界**：本轮只确认服务与网页可访问，没有发起模型请求；此前测试密钥余额不足的问题未在本轮复测。

### OP-2026-10-08-002：真实阶段计时、账号家庭画像恢复与 Jev 两类意图增强

- **目标**：修复截图中的阶段无耗时、已有账号反复被问家庭信息、Jev 是否参与不透明的问题；重点覆盖低碳出行与个性化家庭节能。
- **速度根因与优化**：截图中的流程读取本地 SQLite、按规则判断并因缺信息早返，尚未执行方案模型生成，快速返回本身有真实原因。`Trace` 使用 `perf_counter` 记录每个 start/finish 阶段的 `duration_ms`，记录请求偏移 `elapsed_ms`，区分阶段 span 与即时 event；前端显示毫秒/秒、进行中计时状态及总耗时，不增加人为等待。画像读取、候选信息检查、理解、相关记忆召回、推荐、出行查询、家庭规划、模型及对话保存均在实际工作前后计时；模型/工具沿用原实时回调。嵌套阶段耗时不能简单求和。
- **画像根因**：旧目录 `data/` 与开发目录 `data-dev/` 中稳定账号 ID 一致，但 `account_profiles` 关联的 user_id 不同。当前开发画像有新兴趣和对话，旧关联 ID 保存了家庭人数、地区、面积、设备、电费；此前拆分环境漏迁这组家庭资料。不能因当前有画像记录就声称已经载入这些字段，也不能直接更换当前关联 ID 而丢失新记录。
- **恢复操作**：新增显式恢复模块 `src/user_profile/recovery.py` 和默认只预览的 `scripts/recover_household_profile.py`。核对两端稳定账号 ID，仅补目标不存在的字段，保留目标 user_id、新兴趣、委托级别与显式 false/zero/empty/null。修改前用 SQLite backup 捕获 WAL；写失败回滚，重复运行无新增改动。本次恢复五个字段：city / family_size / home_size_sqm / appliances / monthly_electricity_bill。备份位于 `.dev-run/profile-recovery/20261008-150858-b1283147/`。旧源数据库只读，运行时继续只使用当前 DATA_DIR，不自动跨环境查询。
- **画像来源与展示**：恢复字段保存 `legacy_account_recovery` / `unconfirmed`，图谱保持历史未核对来源；不把历史记录冒充新问卷或新聊天证词。将旧设备英文代码规范为中文，普通 water_heater 保持“热水器”，不擅自推断电热水器或燃气设备。执行摘要和画像页显示实际已知家庭信息及待核对提示，基础问卷未填改为“基础信息未填写”，避免误显示新用户。个性化上下文刷新最新持久化画像；家庭草案明确提示历史信息可由用户纠正。
- **Jev 根因与优化**：本地已配置 active，但此前明确规划被状态机直接接管；已有调用日志也出现连接失败、0.56 低置信回退。因此不能将配置 true 等同实际发挥作用。两项主任务的明确规划/澄清后选择方案现在调用已启用的 Jev，补充两类判据和最近对话说明；取消、填槽、历史追问等继续确定性控制。保留 0.8 阈值、有限超时、输出校验和观察模式；Jev 若与明确请求冲突或调用失败则保留安全回退。响应和轨迹记录采用来源、choice/confidence/threshold/latency/outcome，日志不含凭据或用户原始消息。
- **在线证据**：使用两个不含真实账号资料的合成请求调用配置的 OpenRouter Jev。家庭节能为 energy_plan/source=jev/applied=true，约 3069.51ms；低碳出行为 travel_plan/source=jev/applied=true，约 4084.78ms。报告 `.dev-run/jev-tasks-20261008-230809.json`。仅证明两例在线调用与路由成功，不证明总体准确率提升；返回置信度 1 不等于已测得 100% 准确率。Jev 本轮职责为意图识别，家庭行动排序仍由另一独立开关控制。
- **恢复验证**：只读查询目标关联画像，在内存解析家庭信息并生成方案，missing_fields 为空、plan.blocked=false、候选行动 4 项、原有兴趣 3 项保留；未借用用户 token 发聊天请求、未保存测试方案。证据 `.dev-run/recovered-household-check.json`。
- **回归与踩坑**：先有 172 passed；追加画像页面、刷新及观察模式检查后，首轮 223 passed / 1 failed，失败是新测试把观察模式 outcome 错写为 understanding_shadow，现有 Jev 约定为 shadow，按真实契约修正后最终 **224 passed / 3 skipped / 2 deselected**。3 项为未开启的旧在线 Jev 测试；2 项为未适配现有鉴权的旧匿名 live endpoint 测试。新增 16 项覆盖单调计时、成功/低置信/402/冲突/观察模式、稳定身份迁移、备份、幂等、保留新值和失败回滚。Node 前端画像/轨迹回归通过，登录引导 18 场景通过，页面脚本语法编译和 Python py_compile 通过。现有 planner utcnow 弃用及旧 test_server_running 返回 bool 的警告未计作效果证据。命令工具普通模式仍在进程初始化时失败，获准提升权限完成必要操作；初次查询假设 accounts 有 user_id、初次文件定位使用旧路径，按实际关联表与模块位置纠正。
- **边界与待加载**：没有全仓回归、负载测试或真实账号模型回答验收；之前 DeepSeek 测试凭据 402 仍不能推断用户个人密钥状态。当前改动和恢复结果已完成，指定 GreenAgent 服务重载及局域网复核结果随后追加。
- **运行复核/系统授权状态**：指定 NSSM 服务重启已发起，但 Windows UAC 返回“操作已被用户取消”，重载标志仍为上一轮 2026-10-07T22:39:57，不能宣称本轮后端已加载。已说明系统授权来源并请求选择重新发起或手动重启；当前服务继续 Running。回环和原局域网首页/ready/health 均 200，首页已含计时及家庭画像 UI（静态文件按请求读取）。最初冒烟按原始字节比较 HTML，因服务器 read_text 的换行规范化与本地混合 CRLF/LF 不同而误报；改为按规范化文本比较，不改服务内容。最新核心 39 项回归通过。等待服务重载后的功能生效确认。
- **最终页面证据**：规范化后两个地址的首页均与最新工作区 HTML 一致、包含 traceDurationText 和家庭节能画像面板；ready=true、health 200。记录 `.dev-run/service-stage-check.json`；Node 三组前端回归再次通过。该结果确认网页版本，不替代后台服务重载的证据。

### OP-2026-10-08-003：知识统计加载延迟诊断与页面自动恢复

- **目标**：回答“知识条目未加载是否有延迟”，检查实际索引状态，修复首次统计失败后页面持续显示问号/旧数字的问题。
- **在线检查**：23:43:28 从用户原网址查询 `/api/knowledge/stats`，HTTP 200，约 157ms，知识文件 44 个、向量索引 763 条、BM25 索引 763 条；`/api/rag/stats` 为 enabled=true / engine=ok；`/api/health` 为 ok，向量库 count=763。`/api/rag/status` 为 idle / progress=0 / total=0，是当前没有重建任务，不是持久索引为空。读取日志确认服务在 23:40 重新初始化，之前管理员重载标志文件的旧时间不能证明服务没有被用户通过其他入口重启。
- **延迟来源与限制**：调度器约 23:40:12 启动异步 RAG 初始化，23:41:46 日志进入 SentenceTransformer 模型加载，23:41:52 确认已有 763 条记录并跳过全量构建，总体启动窗口约 100 秒。代码初始化包含 Python/模型依赖加载、模型加载与持久索引/BM25 恢复；没有人为 100 秒 sleep。不把这一总窗口全部归因于下载，也不把记录数量当作真实检索效果验收。
- **前端根因与改动**：页面只在打开时调用一次 loadKnowledgeStats；网络错误后显示问号，需要用户点击，且未检查 HTTP 状态，500 错误 JSON 有可能被错误展示成零。`web/index.html` 增加“加载中”与本次真实等待秒数，校验 HTTP 和响应字段；失败/有文件但索引未就绪时按 2→4→8→15 秒封顶退避，最多自动重试 8 次并保留点击重试。正在请求时不发并行请求，不因显示计时重复触发后台初始化；成功和失败均清理等待计时器，成功清除旧错误状态。不修改真实账号、知识内容或索引。
- **计数修正**：此前前端与后端都把向量 763 + BM25 763 相加显示 1526，混淆了同一批内容的两套索引。前端改为显示知识块规模（取两套索引数量的较大值），两套索引数和文件数保留在提示中；当前显示 763。此次仅改前端，旧后端 total_documents 字段仍是索引数相加，未声称接口计数已去重。此项数字变化不代表知识被删除。
- **验证**：新增 `tests/knowledge_stats_ui_regression.cjs`，7 场景通过：正常索引/不重复计数、首次真实等待提示、HTTP 503、网络关闭、错误 JSON、重试恢复、待就绪和达到重试上限、空知识库及响应校验。页面内联脚本语法编译通过，画像/轨迹回归通过，登录引导 18 场景通过；只修改网页，未运行 Python 测试、未重启服务。本轮没有真实模型请求或检索准确率评测。
- **其他发现**：最近日志中 `/api/policy/latest` 有 `policies.category` 列不存在的数据库兼容错误。它是政策接口的独立故障，不能归为知识索引加载延迟；本轮未更改政策表或触发政策同步。初次按旧文档读取 knowledge.py/embeddings.py 未找到文件，按实际 system.py/embedder.py 定位。
- **生效方式**：首页每次从磁盘读取，网页刷新即可加载本轮前端修改；无需为了此项页面修复再次重启后台。最后对原网址及工作区页面一致性复核结果随后记录。
- **最终复核**：本机和原局域网首页均 200，规范化文本与最新工作区 HTML 一致，ready=true、health 200；知识统计再次 200（约 168ms）、44 个文件、两套索引各 763 条，RAG engine=ok。当前监听 PID 为 21300；Windows 未返回该进程 StartTime/Path，因此重启初始化结论依据 23:40 的启动日志，不依据不可用进程字段。目标 diff 空白检查通过。记录已追加，前端 Ctrl+F5 刷新生效。

### OP-2026-10-09-001：链接分享与局域网访问范围核查

- **目标**：确认当前链接能否发送给其他人打开，明确局域网和外网访问边界。
- **只读核查**：指定 GreenAgent 服务 Running / Automatic；TCP 8000 监听 `0.0.0.0`，PID 21300；WLAN 地址为 `10.61.14.236/16`。本机直接请求 `http://10.61.14.236:8000/` 返回 200，`/api/ready` 返回 200 / ready=true。
- **防火墙证据**：已启用的 `GreenAgent Port 8000 (LAN)` 入站规则为 Allow、Profile Any、TCP 本地端口 8000、LocalAddress Any，RemoteAddress 仅 `10.61.0.0/255.255.0.0`。因此具备路由和网络互通的该网段设备符合本机放行条件；同一校园网的其他网段仍可能不满足规则，不能仅看 Wi-Fi 名称推断可访问。
- **分享结论**：当前可以发送原内网网址供可互通的 10.61.x.x 设备访问。该私网地址不能作为直接面向互联网的公开网址；手机流量或校外网络需要另行配置公网入口/转发与 HTTPS。主机需保持运行、联网，睡眠和 IP 改变会影响链接。
- **验证边界与踩坑**：本轮仅从主机检查，不代表已从第二台电脑或校外验证。初次 PowerShell 混合不同对象的表格输出导致网卡/监听字段空白，改为分别 JSON 序列化确认真实数据；查到规则名称也不足以判断开放范围，进一步核对端口和 RemoteAddress 后确认 /16 限制。未发现 cloudflared/frpc/ngrok 进程，仅作为补充信息，不据此排除所有可能的公网代理。
- **改动范围**：只追加本日志；未修改防火墙、服务、账号或网络配置，未运行实现测试、未重新部署或重启。

### OP-2026-10-09-002：Streamlit 公网分享方案调研

- **目标**：核对 Streamlit 是否适合让获得链接的校外用户使用现有 Agent；本轮为方案咨询，不执行迁移、发布或新增服务。
- **官方资料**：核查 Streamlit 的 [部署](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)、[公开分享](https://docs.streamlit.io/deploy/streamlit-community-cloud/share-your-app)、[应用文件组织](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/file-organization)、[数据连接](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data) 文档。Community Cloud 可部署 Streamlit 入口并提供 streamlit.app 链接，设置公开后可分享；仅在当前本机运行 Streamlit 仍需解决公网可达问题。
- **数据持久性边界**：官方明确 Community Cloud 不保证本地文件存储持久性。因此不能直接把当前账号、画像、对话、使用日志、报告和向量索引放在其临时本地目录并宣称可用于毕设长期采集；需要外部持久数据库/存储或现有可公网访问的持久后端。这个限制针对 Community Cloud，不能泛化为所有 Streamlit 自托管部署。
- **现有项目匹配**：只读复核现项目为 ThreadingHTTPServer + HTML/JS 同源 API，未发现 Streamlit 入口；登录身份、画像、聊天记忆、地图、SSE 执行轨迹与报告已有实现。Agent Python 核心可复用，但改 Streamlit 需新界面入口与会话/地图/轨迹/报告接入，不能直接把当前 HTTP main.py 上传作为 Streamlit 应用部署。只托管一个新前端，也不能让云端自动访问当前 10.61 私网后端。
- **建议**：用户既有要求为本机主机、Codex 开发、开发/生产隔离和长期使用记录，优先保留当前网页，为独立线上实例配置公网 HTTPS 入口；长期常开需求可迁移至云主机。Streamlit 可作为单独的简化演示入口，公开分享与应用自身注册登录仍需分别配置。localhost 报告链接仅指向访问者自身电脑，对外分享应使用公网域名主页/对应报告地址。
- **部署踩坑**：只读子任务发现 start_public.bat 保留旧项目路径并有占用端口进程终止操作；Dockerfile 缺少 knowledge_base/plugins 等运行资产复制，现部署模板仍需检查后才能使用，不能把“已有模板”当作线上部署已经完成。未运行这些脚本，未暴露当前开发数据，也未发布现有报告链接。
- **执行范围**：按当前允许的协作模式，子任务只读核对代码和部署资产，主任务查询官方资料；只追加本日志，不修改业务代码、密钥、账号或防火墙，未运行测试。方案可行性是代码与文档分析，未在 Community Cloud 或公网实施验证。

### OP-2026-10-09-003：独立公网 HTTPS 内测入口与轮询执行过程

- **目标与授权**：用户明确要求“增加公网 https 入口”。检查本机不存在已配置的 Cloudflare 账号/命名 Tunnel，用户不清楚是否已有域名，因此先实施无需账号的 Quick Tunnel。没有购买域名、创建付费账户或迁移 Streamlit。
- **原脚本问题**：`start_public.bat` 硬编码旧目录并按端口强杀进程；`stop_public.bat` 会结束所有 Cloudflared，可能影响开发服务与其他任务。替换为调用新 `scripts/public_server.py`，仅管理自己的 supervisor/子进程，记录 PID、OS 创建时间与程序路径；未知端口占用/旧 PID 拒绝处理，不再杀 8000 进程。
- **环境隔离**：保留 NSSM `GreenAgent` / 开发端口 8000 / `.env` / `data-dev`。新增公网生产进程，`ENV=production`、`.env.prod`、绝对 `DATA_DIR=data-prod`、仅绑定 `127.0.0.1:8001`。发布时复制 src/web/plugins/config/knowledge_base 到 `.public-run/releases/<版本>` 并生成 SHA256 清单；开发代码改动不会直接覆盖运行中的生产静态资源。复用本机 `.venv`，依赖版本仍共享，后续独立依赖环境是更强隔离项。首次生产配置只复制有效的必要 provider/地图/Jev 设置，排除占位符、强 mock、开发加密主密钥；未复制开发账号、用户画像、个人 API Key、会话或历史。生产个人 Key 使用自己的数据目录和主密钥。生产配置后续不会被开发 `.env` 自动覆盖。
- **实时传输踩坑与优化**：Cloudflare 官方明确 Quick Tunnel 不支持 SSE，直接映射旧页面会使执行进度卡住。增加公开但只返回传输方式的 capabilities 接口，以及登录后 POST jobs / GET 本人 job 的短 HTTP 请求轮询。真实 Trace 回调增量返回，前端约每 1.5 秒更新，保留服务器实际阶段耗时。异步线程显式设置并清理用户 Key 的 ContextVar 和 trace；不得复用已结束请求的 handler/socket。每用户最多 1 个运行任务、全局 8 个，消息限制 8000 字，随机 job ID 强所有者校验，完成缓存 600 秒/64 个。断线继续 GET 原任务，不再次 POST，防止重复问答/扣费。公网轮询模式关闭旧同步与 SSE 执行入口，避免绕过并发限制；开发仍默认 SSE。重启后内存 job 状态失效，完成对话仍沿用既有 SQLite 持久化；发布中未完成问答可能中断。
- **实际访问边界修复**：发现全局反馈统计/负反馈、按任意 message_id 查询评论、实验 ReAct 等接口不适合普通公网用户。`PUBLIC_GATEWAY=true` 关闭内部/全局反馈、metrics、MCP/工具/插件管理、debug、知识重载、政策写入等端点，并强制 protected 路由鉴权。定位接口忽略 query.user_id，只使用 token 中的本人身份；匿名保持 IP 定位。报告保留随机 secret 链接匿名分享设计，但修复已有 token 时目录 owner 判断不匹配 `by-user/...` 的问题，增加 no-store/referrer 限制；生成报告地址默认同源相对路径，消除公网用户访问 localhost 的错误。
- **限流与审计**：生产只绑定回环，明确可信代理 127.0.0.1；仅可信 peer 才接受校验后的 CF-Connecting-IP，其他 XFF 从右解析可信链，避免任意前置 IP 绕过。生产 180 次/分钟/IP，轮询间隔 1.5 秒，避免旧 60 配额把正常进度请求全部阻断。审计使用同一真实 IP 解析，记录任务开始/完成；排除每次 GET 轮询的业务审计，避免把一次问答计成几十次使用。
- **政策接口兼容故障**：新生产空库也复现 `/api/policy/latest` 500，证实并非仅旧开发数据有问题。registry 的旧 policies/update_logs 与 PolicyUpdater 所需新列不一致，category 索引在迁移前创建失败；只补 category 仍会遇到 fetched_at/checked_at 的旧 NOT NULL 约束。统一 schema，事务内幂等补列/回填，再建索引，保留原行 ID、正文和旧列；写入兼容旧必填列/唯一约束，详情按列名读取避免 ALTER 后列顺序错位。测试先在临时库证明兼容，生产加载最终副本后执行相同迁移。
- **隧道网络诊断**：初次使用已有 Cloudflared 2026.7.2（Cloudflare 数字签名有效、SHA256 cdb5d4432f6ae1595654a692a51308b69d2bf7af961f5578d9391837cf072df9）+ HTTP/2。虽获得候选 URL，但边缘 TLS EOF，实际未连通。FlClash 全局 TUN/fake-ip 将边缘解析为 198.18.x.x；真实官方 IPv4 TCP 7844 可建立连接却 TLS 失败，绑定 WLAN 超时，现有 SOCKS 路径也失败。不能将 TCP connect、已打印网址或本机 ready=200 当作公网成功。源码证明 dns-resolver-addrs 是 Virtual DNS 配置，不能假设能纠正 edge discovery；未引入内部测试 --edge 参数或关闭 TLS 校验。
- **网络解决与工具校验**：从 Cloudflare 官方 GitHub 下载 2026.10.0 到被忽略的 `.public-run/cloudflared/`，匹配发行 asset SHA256 `86aee4017b26625cee8484c113558f48effa4cd47f7aa05fcf425604e5d2b23c`，Authenticode Cloudflare 签名 Valid。仅为公网进程改 QUIC，官方启动预检确认 UDP 通道通过/TCP 仍失败，隧道注册并 `/ready` 200。无需修改 FlClash、系统 DNS、hosts、路由或防火墙；此前关于调整整机代理的询问因找到进程级路径已说明无需操作。`network.json` 保存 quic；默认脚本支持 auto，不再假设校园 UDP 一定不可用。状态管理器只在 edge `/ready` 通过后输出可用 public_url，重连日志按尝试分开，避免旧连接日志误判成功。
- **测试证据**：最终相关 Python 回归 **149 passed**（管理隔离 7、公网边界 77、轮询 13、政策兼容 6、已有上下文 23/计时画像Jev16/政策limit7），6 条已有 utcnow 弃用警告；新增轮询 Node 9 场景，已有轨迹/知识7/画像/引导18回归通过。另边界 agent 的鉴权/安全相关 140 项全过。旧 main.py Windows stdout 重包装会破坏 pytest capture，扩展用例通过 `-s` 运行；不是把连锁 capture errors 当业务失败。全部单元用例为合成信息/临时库，没有真实模型调用或修改真实用户记录。
- **首轮在线证据与边界**：公网 HTTPS 首页/ready/capabilities/knowledge stats 200，capabilities=polling，向量/BM25 各 763、知识文件44；metrics 404、匿名 job 401。开发 8000 PID21300、0.0.0.0 保持，生产仅回环8001。外部 web 检索工具不能抓取随机 Tunnel URL，尚无第二台电脑/手机流量验证；本机 HTTPS 请求确实经公网域名通过 Cloudflare，不等于所有访问网络都已实测。首轮公共网址用于验证，最终加载政策修复后会重新分配网址，随后追加最终 URL 和复核结果。
- **文档与工具踩坑**：更新 PUBLIC_HTTPS.md 并纠正旧部署说明的 24 小时有效、第三方不可见明文、自动获得稳定域名等错误。首次 apply_patch 同一文件 delete/add 验证失败，拆分处理；旧部署说明 delete 操作工具失败，核对不是链接/只读后通过获准的原生 PowerShell 写入完成。所有操作记录与生产配置均保留，密钥未打印/未入仓。没有将临时入口承诺为正式固定域名或高可用服务。
- **最后兼容修复**：开发 8000 尚未重启，真实检查 capabilities 返回 404。共享工作区网页已增加能力查询，若直接抛错会中断旧开发后端聊天。因此仅 capabilities 404 时兼容其已存在的 SSE；503/网络错误不盲目回退或发新轮。追加 Node 用例，轮询组最终 10 场景通过。生产副本继续使用 capabilities=polling，开发服务无需为此重启。
- **最终发布与复核**：最终版本 `20261009-005809-c319d6` 已加载，公网地址 `https://findlaw-personal-sufficient-track.trycloudflare.com/`，supervisor PID1028；隧道使用已验证签名的新版 binary/QUIC，状态 running。经最终 HTTPS 域名验证首页、ready、capabilities、knowledge stats、policy latest 均200，匿名 GET/POST job 均401，metrics404。开发 GreenAgent 继续 Running、8000 PID21300；公网只绑定127.0.0.1:8001。最终证据 `.public-run/https-verification.json`；已请求在应用内打开网页，工具返回 queued，等待界面显示，不将其视为浏览器已渲染验收。生产账号数0、审计已有记录，证明开发账户未复制；邀请码仍启用，公网访客需重新注册并配置自己的有效 LLM Key。真实代理 IP 的审计并非全部为回环。未替真实用户发起模型回答、未证明全部问答效果或跨网络可用性；未安装公网开机自启服务，当前后台 supervisor 常驻，只要电脑/隧道在线可继续使用，重启后需重新启动并获取新地址。后续固定域名和命名 Tunnel 应作为独立配置步骤。

### OP-2026-10-09-004：公网入口与开发用户数据隔离再次确认

- **目标**：回答用户“该网址是否为公网、是否没有 data-dev 数据”。
- **只读证据**：公网管理器仍 running，public_url 为 findlaw-personal-sufficient-track.trycloudflare.com，生产 DATA_DIR 明确为 D:\green-agent\data-prod，回环端口8001；经该 HTTPS 域名 /api/ready 返回200、ready=true。
- **账号核对**：两套 accounts.db 均以 SQLite只读模式打开，只输出数量和目标账号是否存在，不输出密码、token或个人Key。开发库有4个账号、rdkzqd存在；生产库0个账号、rdkzqd不存在。与首次发布未迁移开发账号/画像/对话的设计一致。
- **说明与边界**：公网复用的是程序与知识内容副本，个人数据独立；公网需重新注册，不会自动加载开发画像。未复制或删除任一账号记录，未修改运行配置、启停服务或执行模型测试；仅追加本日志。

### OP-2026-10-09-005：仅迁移 rdkzqd 到独立公网数据环境

- **授权与目标**：用户要求迁移开发数据，并明确选择“仅迁移 rdkzqd 的账号、画像和历史记录”。源为 data-dev，目标为 data-prod，保留账号与画像原标识以及原密码；迁移后两套数据仍独立，不设置持续同步。
- **范围核对**：真实只读审计确认账号/画像关联/个人 Key 各1条；画像1条、图节点9、图边8、事实证据5；短期会话及其元数据各1；长期记忆10；对话理解状态1；家庭画像与家庭节能方案各1；本人HTML报告1份及对应日期副本1份。其他三个账号、登录会话、全局审计、执行检查点、共享缓存不导入。生产现有8条审计需要保留。
- **新增实现**：scripts/migrate_account.py 默认仅预演，按明确表名单及账号/用户/会话所有者筛选；检查目标身份、表结构、主键归属及报告冲突；缺少的个人Key、图谱和对话状态表按源DDL建立。已有生产记录保留，重复运行不重复插入。使用SQLite backup API备份，包含已提交但未checkpoint的WAL记录；个人Key在内存解密，再用独立生产主密钥重新加密。docs/ACCOUNT_MIGRATION.md记录使用与恢复要求，默认备份目录加入Git忽略。
- **踩坑与优化**：① ATTACH下的WAL不保证多数据库断电提交原子性，改为目标应用停止写入后切DELETE + synchronous FULL，用super-journal提交，再恢复原WAL。②主密钥环境值必须strip后派生，与运行时算法一致。③文件磁盘满可能只写了一部分，独占创建成功后立即登记回滚路径，fsync后才提交SQL；异常删除本次创建的完整或部分文件。④生产有密钥行但主密钥丢失时拒绝生成替代密钥；源/目标共享主密钥也拒绝。⑤完成收据写入失败不能把已经提交的迁移误报为未提交。⑥本机venv启动器PID与真正监听8001的Python子进程不同，只终止启动器会遗留服务，需要核对同一进程句柄、创建时间、程序路径、父子关系和回环监听者。
- **预演与测试**：实际数据预演通过，只输出数量和一致性状态，无密码/Key/对话正文。隔离迁移回归31项通过，覆盖账号筛选、画像身份映射、图谱/历史、Key重加密、WAL备份、九库DELETE/FULL与WAL恢复、身份/整数主键冲突、目标较新数据保留、幂等、SQL和文件故障回滚、活动WAL写者拒绝、密钥缺失/复用和工作记忆归属。测试仅用合成临时数据，不调用真实模型。
- **公网恢复控制**：新增 scripts/migrate_live_account.py，预演及身份核验通过后，先启动持有原进程句柄的独立watchdog，再短暂停监督进程、停止公网应用。迁移结束通过命名mutex协调一次恢复，再等待原监督进程拉起新应用。watchdog遇到工具崩溃/超时/诊断异常时先确认迁移工具已退出，再恢复监督进程，避免写入重叠；日志、命令参数和维护租约不含用户密钥。public_server.py 的 restart-app 和正常 stop_child 同步修复venv真实后端归属核验。源码修改只影响控制工具，运行中的应用仍使用原发布副本。
- **历史报告兼容**：只读发现历史助手消息有2处localhost绝对链接，均指向同一本人报告。迁移副本仅将有真实owned文件对应的本机8000链接改为相对 /api/reports/ 地址；用户消息、外部网址、他人和不存在的报告链接不改。开发库与source备份保留原文。新增两项合成回归覆盖该限定条件。
- **最终测试**：完整隔离回归 **99 passed in 16.00s**（迁移33、应用重启/后端身份42、已有公网管理7、在线维护/watchdog17）；所有用例使用合成临时资料，不调用真实模型。5个Python脚本语法解析通过，Git diff空白检查通过；pytest配置优先级与Git CRLF提示不属于业务错误。
- **实际执行**：2026-10-09本机08:47，通过已授权的在线迁移入口执行；维护租约记录暂停08:47:07、恢复08:47:09。插入所选 **41条记录、复制2份报告文件、重定位2处历史报告链接**，个人Key重新加密成功。备份与manifest在 `.public-run/migrations/20261009-084708-0f429119/`，包含SQLite源快照与原生产库备份；维护租约已resumed。未暂停开发服务。
- **数据一致性核对**：只读逐字段比对全部选中记录通过（个人Key验证解密后相同、短期消息按上述链接重定位规则比对）；图节点9、图边8、证据5、短期会话1、长期记忆10、家庭画像/方案各1、对话状态1均匹配。生产账号数由0变1，开发仍4；所选源记录与备份一致，源未被改写；生产登录会话0，原8条公网审计全部保留。个人Key密文不同、明文一致、开发与生产主密钥不同，未输出密码/hash/Key/消息正文。报告磁盘副本与源字节一致。核对记录在同目录 verification.json。
- **服务和HTTPS核对**：原地址 `https://findlaw-personal-sufficient-track.trycloudflare.com/` 保持；supervisor PID1028、tunnel PID4480和run_id不变。应用新launcher PID7912、实际listener PID21160，仅127.0.0.1:8001；开发GreenAgent Running、8000仍0.0.0.0/PID21300且ready=true。经公网首页、ready、实际 /api/chat/capabilities、知识统计及本人报告均200；transport=polling，匿名画像读取401。本人报告正文与实际路由的UTF-8文本响应一致，原secret文件名保留；没有公布私密报告URL。证据同目录 public-verification.json。
- **验收脚本踩坑**：首次误写 /api/capabilities 得到404，按实际前端/路由纠正为 /api/chat/capabilities，并使用transport字段；首次按磁盘原始CRLF字节比对HTTP报告失败，确认路由read_text会归一化为LF后，按真实文本语义核对通过。两次均为检查脚本错误，没有修改应用服务来绕过验收。
- **完成与边界**：rdkzqd可以使用原用户名和密码在原公网入口重新登录，无需重新注册；画像、历史上下文、节能方案和个人Key已经进入独立data-prod。开发/生产之后各自写入，不自动同步。未代用户使用真实密码登录，未用迁移的Key发起收费模型问答；本次证明迁移与服务就绪，不重复承诺全部问答效果或所有外网网络已实测。

### OP-2026-10-09-006：修复 HTML 可视化报告在公网聊天中不能点击

- **目标**：响应“html可视化报告不能点击了”，修复聊天里的报告入口，并发布到当前公网实例。
- **根因**：后端已使用同站点 `/api/reports/...` 地址，迁移记录也采用该地址；但 `web/index.html` 的 `formatContent()` 只匹配HTTP/HTTPS Markdown和裸URL，所以“点击此处直接打开报告”被作为普通文字显示。打字动画结束也调用同一函数，故不是打字速度或报告生成失败。只读确认工作区与公开快照相关文件完全一致，排除发布旧代码；报告文件存在。
- **改动与优化**：前端新增 `isSafeReportPath()`，完整匹配本人目录的年月HTML路径或日期目录HTML路径；Markdown按钮与裸报告路径都能生成 `<a>`。保留转义、`target=_blank`、`noopener/noreferrer`，不放行javascript/data/file、协议相对网址、任意站内路径或路径穿越。裸链接的ASCII尾标点留在链接外。此次未改用户画像、对话或报告正文。
- **发布**：2026-10-09本机22:16，先备份旧页面和manifest，再原子替换当前快照 `20261009-005809-c319d6/web/index.html`，同步更新manifest该文件SHA并追加更新原因。源码与公开文件SHA一致，部署收据保存在 `.public-run/ui-updates/20261009-221619-e38e6500/`。首页每次从磁盘读取，因此无需重启应用/监督进程/隧道，全部进程身份与原公网网址保持，账号数据隔离不变。这是一次有备份与清单的明确静态页发布，开发工作区之后的改动仍不会自动发布。
- **检查证据**：5个页面内联脚本语法编译成功，没有执行页面脚本或运行自动化测试。经原HTTPS域名加 `?ui=20261009-report-links` 读取到的新页面与实际发布页的UTF-8文本完全相同，包含新报告路径格式化函数；ready正常。读取rdkzqd最新报告返回200，正文与磁盘文本一致，该用户共有2份报告。线上检查收据在同目录 `online-check.json`；日志不写报告secret URL。
- **踩坑**：①PowerShell不能将未展开的 `tests/*report*` 当作Unix路径通配，改用 `rg --files -g`。②首轮脚本编译提取器把同一行外部script标签的关闭标签收入JS，误报Unexpected token；改为正确截取并排除style后5段通过，未修改页面绕过错误。③浏览器自动化runtime连续两次初始化失败（trusted Node process exited unexpectedly）；没有实测浏览器点击，只依据代码路径、语法编译、线上页面一致性及报告HTTP响应确认发布。④已打开的页面仍使用旧脚本，需要Ctrl+F5或加版本查询参数刷新；为避免刷新后找不到原回复，可直接提供该账号最新报告入口。
- **完成与使用**：修复已在原公网入口生效；用户刷新后加载新版链接渲染。公开报告仍沿用随机secret链接设计，报告生成和模型调用没有重复执行；本次没有消耗用户模型额度。

### OP-2026-10-10-001：核对本轮家庭人数画像更新与报告误提示

- **目标**：回答用户“本次对话没有触发画像更新吗？”，核对当前报告对应的真实对话与生产画像写入，避免仅依据页面提示判断保存结果。
- **操作与证据**：以 SQLite `mode=ro` 只读打开 `data-prod/short_term.db`、`user_profiles.db`、`households.db`，定位方案 `plan-a4e5859271`。该轮用户输入为“我家有六个人了”。主画像 `home_energy_usage.family_size=6`，家庭画像同为6；字段证据从版本1的5人（历史恢复、待确认）新增版本2的6人（`chat_explicit`、`confirmed`），记录时间为2026-10-09 23:16:39北京时间。报告于23:16生成，家庭人数显示6，来源显示“本轮对话明确提供”。因此本轮实际完成了人数更新与持久化，不是仅在生成方案时临时使用。
- **根因**：报告模板的“Obsidian 同步”卡片仅检查 `obsidian_writes`；为空就显示“本次未触发画像更新”。当前公网未配置 Obsidian，空路径列表不能代表 SQLite 画像未更新。该文案混淆了主画像持久化与可选笔记同步。
- **待优化点**：家庭节能分支响应仍固定返回空 `profile_updates`，部分通用动态画像更新、会话计数与缓存处理也因提前返回而未经过；后续应统一各分支的实际变更回执，并将数据库保存状态和 Obsidian 同步状态分别展示。挖掘的 `written_to_graph` 是尝试次数，图节点 `updated_at` 会被读取投影刷新，均不能单独作为事实已变更的证据，应核对字段值与证据版本。
- **踩坑**：Windows Python stdout 默认GBK，报告中的emoji导致首轮只读诊断输出编码异常；设置该诊断进程的stdout为UTF-8后完成核查。报告包含大段内嵌供应商脚本，读取时先移除script/style再提取文本，避免输出无关大文件内容。证据时间混用本地无时区与UTC，核对时统一转换为北京时间。
- **范围与完成**：本次只读检查用户指定账号与报告，只追加本操作日志；未改应用代码、生产用户记录、报告文件或进程，未运行测试，也未调用用户模型。确认人数已更新，报告“未触发”提示为展示逻辑缺陷，尚未在此次核查中修复。

### OP-2026-10-10-002：诊断知识统计不可用并恢复公网实例

- **目标**：响应首页“知识统计暂时不可用 · 15秒后自动重试”及“未连接”，区分知识库加载故障与公网入口断开，并恢复此前已授权的公网服务。
- **实际根因**：真实Windows主机上原supervisor、生产app及cloudflared进程均已退出，8001连接拒绝；开发NSSM `GreenAgent`仍Running，8000 readiness返回200。旧状态文件最后更新为2026-10-10 08:22:54北京时间，隧道末段日志为QUIC连接超时；当前日志不足以确定所有进程退出的直接原因，未将网络超时武断认定为进程退出原因。前端知识统计失败统一显示暂不可用，15秒为重试退避上限；健康fetch拒绝显示未连接，两接口均不要求登录，所以截图不是未登录或知识记录被清空所致。
- **恢复操作**：2026-10-10 11:41通过 `scripts/public_server.py start` 启动现有发布版本 `20261009-005809-c319d6`，继续使用隔离的 `data-prod`，未执行deploy或复制开发数据。新run_id为 `7c7d7a88d46d4a88bc547e31757cbfa8`，supervisor PID35016、app launcher PID26728（实际Python子进程PID13768）、tunnel PID39608。使用既有QUIC配置注册新临时入口 `https://favour-telescope-guarantee-mirrors.trycloudflare.com/`；旧临时URL不能视为仍有效的访问入口。
- **恢复期间发现的优化点**：knowledge stats同步通过 `handler.agent` 触发完整GreenAgent构造，Agent单例没有构造锁；后台RAG初始化虽然有锁，但统计请求仍会等待模型加载。两次15秒HTTP诊断超时后，服务端线程继续初始化，重复请求可能再次构造Agent；11:44初始化完成后统计响应恢复至约0.75秒。ready只查DB，不能证明模型与知识接口已就绪。后续应将统计读取与模型冷启动解耦，统一单次初始化状态；本次未为此改代码或重建索引。
- **线上核对**：通过新HTTPS入口读取首页、health、knowledge stats、chat capabilities均200；health=ok，RAG=true，向量索引785、BM25索引785、知识文件44，transport=polling。页面合计1570是两类索引条数相加，不是1570份独立知识文档。收据保存于 `.public-run/recovery-20261010-knowledge.json`，无用户密码、密钥或对话正文。此次未使用用户模型额度、未运行测试。
- **踩坑与边界**：①受限执行环境可能看不到真实主机服务/进程或无法解析域名，首次沙箱检查不作为最终证据；获准只读核对真实主机后确认状态。②仅取得临时网址不代表可用，等待注册并实际检查HTTPS API。③初次stats诊断超时不是最终知识加载失败，等待现有初始化完成后复查；断开诊断连接导致日志中的ConnectionAbortedError，未误认为知识库损坏。④仍采用临时Tunnel和后台监督进程，此次只恢复服务，未配置固定域名或开机自启，网址改变需要重新打开并可能重新登录。

### OP-2026-10-10-003：定位授权改为主动操作、家庭节能报告交互和方案修复

- **目标**：修复页面反复申请定位、报告回复只能复制、年度节省空白、方案切换无差异；同时说明用户仍在转发的旧临时公网网址已失效。
- **定位根因**：首页加载三秒后自动请求GPS，每次发送消息又调用定位，普通家庭节能问题同样触发；逆地理编码也无等待上限。移除自动请求和聊天发送时请求，增加“使用当前位置”按钮，仅主动点击时申请。共享进行中的请求、六秒等待上限、十分钟坐标有效期、经纬度与时间校验、三秒逆编码上限，拒绝或超时后不自动重试。仅明确涉及当前位置/附近的消息附带有效坐标，普通节能问答不附带精确位置；定位失败可手动填写出发地。存储不可用时保留当前页面内存缓存。
- **报告根因与改动**：原Alpine初始化时机早于DOM及底部reportData定义，金额、行动、完成度和Chart图依赖前端初始化而空白。改为Jinja直接输出完整默认报告、CSS节省条形图及行动内容，原生JS仅负责方案切换、打卡和回复。每个追问可填写实际答案（最多4000字），通过同站点URL fragment带回首页输入框，包含方案ID、问题和答案，用户确认发送后才进入聊天；不自动发送。草稿只赋值到输入框、校验长度/方案ID并清除fragment。无脚本时报告仍可读，回复入口不误提交。Obsidian空状态改为“本次未写入Obsidian笔记”，不再误称数据库画像未更新。
- **方案与估算优化**：新增energy/variants.py，基于原设备、舒适条件及排除守卫已通过的候选池，每种重点最多选择三项并说明家庭依据及缺失参数；少折腾按难度和设备检查优先，省钱/减碳仅比较对应指标有年度依据的行动。所有未知指标独立标记，不能用默认零填充；新行动写quantified_fields，旧年度参考金额零在无明确标记时保守视为未知，确实计算的零保留。图表固定展示完整适用行动池并说明范围，选中重点方案单独显示汇总。本份报告四项候选中，少折腾选三项，省钱和减碳各选空调调温一项；只有该项有年度参考量26元、27.905kgCO₂，因此后二者相同有明确解释，不伪造其他设备收益或将空调参考量乘家庭人数。参考量不是实测、保证收益或扣除成本后的净收益。
- **协作审查及兼容修复**：两个代理分别处理报告UI和方案数据，独立只读审查发现新variant_plans/saving_summary重复进入LLM输入，会扩大token并让既有单项数字护栏误拒绝多项合计；从解释及协商输入剔除展示摘要，保持原事实输入。补大整数转浮点OverflowError防护，blocked方案不生成行动组合；聊天两处金额展示改用quantified_fields，避免未知电价显示“¥0”。旧EnergyAction JSON兼容，无数据库迁移。旧独立/api/energy/plan多方案入口尚未统一此次新选项逻辑，当前修复覆盖增强聊天生成的HTML报告。
- **旧报告离线修复**：只读households.db的指定用户/方案，不实例化会改变图时间戳的画像管理器，不调用模型。重渲染保留原画像来源六项、追问三项、原模型解释、今日行动三项及创建时间；模型调用零、数据库写入零。修复指定用户和日期两个报告副本，原secret文件名及原链接保留。预览与保留证据在.dev-run/report-repair-preview.html、report-repair-preview.json；private helper没有放进应用发布包。
- **发布过程与回滚**：2026-10-10 12:10先核对运行进程身份、发布目录和原manifest SHA，备份后原子替换明确的八个源/前端文件及指定报告的两个副本，最后更新manifest。备份、部署收据在.public-run/ui-updates/20261010-121027-f700ce81/。仅调用public_server.py restart-app加载Python修复，公网应用launcher PID26728变12976；supervisor PID35016、tunnel PID39608、run_id和当前favour临时HTTPS网址保留，开发NSSM未重启，data-dev与data-prod仍隔离。文件替换阶段异常有条件回滚，收据写入或后续重启异常需要根据备份恢复。既有chat_jobs仅在内存，重启会丢失运行中/未取回结果的任务状态，持久化对话记录仍保留；此处是运行维护待优化点。发布后紧接重启，减少旧Python读新模板的短暂混用窗口。
- **踩坑记录**：①首次发布预检按两个报告文件同名查找，实际日期副本有用户前缀；预检在任何备份/写入前退出。只读确定两个实际路径后改用明确路径并核对原SHA，不扩大到其他用户报告。②最初“今日行动”恢复查找误命中内联script全文，改为只查标题元素并按既有行动标题匹配，三项均恢复。③HTML脚本提取不能用粗糙正则，CSS注释或外部script关闭标签会造成假语法错误，改用HTMLParser筛选真实内联JS。④Windows stdout默认GBK遇到emoji/货币符号异常，诊断进程改UTF-8；报告write_text的换行转换曾影响SHA，预览改为write_bytes，线上比较按路由read_text后的UTF-8文本。⑤草稿百分号编码中文会膨胀，长度上限由24000修为75000，并继续限制实际问题/答案长度。
- **检查范围与公网说明**：应用Python AST、Jinja和实际内联JS语法编译通过；离线输出具有三组行动、三份回复表单及三行节省构成，无Alpine指令。未运行测试套件、未借用真实账号token发送聊天、未消耗用户模型额度。旧findlaw域名的ready请求TLS失败无HTTP响应，当前favour域名ready返回200；临时隧道退出后旧网址不能作为入口。微信内置浏览器及其他用户设备未实测，不能承诺所有网络可访问；公网链接与微信是否拦截是不同层面的状态。
- **最终线上证据**：2026-10-10 12:13，当前HTTPS首页、指定报告、ready、health、knowledge stats、chat capabilities均200；首页与实际发布文件文本一致，报告与离线预览一致，八个文件与源码及manifest SHA一致。ready=true、health=ok、RAG=true，44知识文件、向量785、BM25 785，polling正常；公网知识统计约0.74秒。重启后单次本机统计请求等待约61.3秒冷初始化后完成，未通过重复超时请求并发触发构造；这仍是此前记录的冷加载待优化点。线上收据为上述备份目录online-check.json。supervisor/tunnel身份及网址保持，应用新PID12976；没有实测微信点击或浏览器交互。

### OP-2026-10-10-004：统一最新画像摘要与明确事实写入来源

- **目标**：解释并修复当前账号摘要缺地区/年龄、家庭人数与动态画像不一致的问题；保持主画像、图谱和展示使用同一份当前环境资料。
- **只读证据**：核对rdkzqd对应生产user_id cc5fc463-0af。basic_info.region/age_group为空，family_type为粗分类5+；home_energy_usage及图谱均为family_size=6，证据版本2为chat_explicit/confirmed；city=chongqing，来源legacy_account_recovery/unconfirmed。data-dev仍5人，生产已6人，不能为了修展示从开发覆盖生产。旧关联画像与当前画像年龄段均为空；扫描该账号已保存的一份短期会话和长期记忆，未发现明确年龄自述/年龄记忆。此结论仅覆盖现存已保存记录，不把空值伪造为默认年龄。
- **摘要根因**：聊天/profile命令只取basic_info.region/age_group/family_type且未refresh，地区虽保存在家庭结构化字段却显示未填，精确6人被粗分类5+替代。画像页personalization虽refresh但basic_info_summary同样仅拼基础字段；ReAct画像prompt也只取旧基础地区。图谱是结构化画像的投影视图，当前图谱已保存6人，但旧摘要未正确汇总事实来源，不能把这次展示问题误判为人数未写入或账号身份混用。
- **读取和展示改动**：新增纯函数user_profile/summary.py，统一输出region/age_group/family字段值、显示、来源、确认状态与路径。优先同环境当前结构化信息，精确人数优先粗分类；基础地区空时使用当前家庭city，英文key转中文并保留历史待核对。只有相关结构化键缺失时才接受无冲突、同user_id、可信来源的图谱补充，显式空值不从旧图复活，不把推断/默认节点当事实。/profile、personalization及ReAct画像prompt共用此函数；GET profile强制刷新。前端分别展示地区、年龄段、家庭和来源，并禁用该GET请求缓存，删除console输出整个画像响应。当前离线摘要为重庆（历史恢复待核对）、年龄段未填写、6人家庭；不会修改真实账号年龄或地区来凑展示。
- **动态写入缺陷**：独立代理确认原profile_mining仅改graph及households.db，manager.update_profile随后用旧主画像投影重建同名节点；普通聊天/澄清/出行等分支没有节能分支remember_confirmed的补救。原图节点按最高confidence更新，相同置信度的纠正也可能被忽略。原候选解析有“南京”先命中单字京、“3个空调”被当人数、否定设备仍被认定拥有等污染风险，因此不能将所有regex候选提升为已确认事实。
- **明确事实入口改动**：新增user_profile/conversation_facts.py，保守解析明确本人当前家庭人数、居住地区、年龄段和优先偏好；人数必须带人/口人和家庭自述，居住地区必须完整城市名及居住陈述，年龄仅本人明确年龄或已有年龄范围，不以旅行城市、问题、第三人、引号例句、假设、否定或历史句写画像。年龄18–120仅映射已有年龄段，不保存精确生日。更新值和字段级_evidence在一次manager.update_profile中提交，图谱同事务投影；后续节能从主画像派生家庭资料，不再让旧主画像覆盖新增图事实。聊天在意图分流前执行此入口，保存失败显示失败，不宣称成功；mining候选模式只观察，公开skill执行也使用同一明确事实入口。新增年龄图谱投影，city有当前usage事实时不再用基础地区无条件改写来源。
- **范围与边界**：本轮统一的明确事实字段是地区、年龄段、家庭人数和偏好；设备、费用、舒适和行为反馈继续沿用现有节能hints及remember_confirmed流程，未将泛化候选都写入事实。现存报告仍是当时方案快照，本轮不改报告，不把历史报告当实时画像。原私有_write_to_graph兼容方法仍在文件中，公开execute和主聊天路径已绕开；不能据此宣称所有旧私有调用均重构完毕。
- **检查与操作记录**：六个应用Python文件及私有发布助手AST语法编译通过，首页两段实际内联JS编译通过；SQLite mode=ro读取指定账号后调用纯摘要函数，摘要与现有city/family_size证据一致，收据.dev-run/profile-summary-inspection.json。没有实例化真实画像管理器做诊断，没有使用账号token登录或发聊天，没有运行/新增测试或调用模型，数据库写入零。发布助手限定七个文件，核验原manifest SHA与进程身份、先备份后原子替换、清单最后写入，异常按原内容回滚；准备仅重启公网应用并保留现有隧道网址。
- **踩坑与优化点**：①前一轮将家庭字段恢复到usage但基础region仍空，显示层不能只看问卷字段。②5+是分类而非精确人数。③图的updated_at会因既有读取投影而刷新，核对事实应看字段值和证据版本。④同值的历史资料再次被用户确认也需要升级证据来源，不能仅用值变化决定保存。⑤中英文city不同但指同一城市时，来源应使用字段自己的evidence，不能误标成表单填写。⑥原candidate parse保留用于观察，不把候选数/尝试写入数当成功写入数；新增保存回执只包含实际提交的字段名。
- **实际发布与线上证据**：2026-10-10 13:44完成七文件发布，备份和收据在.public-run/ui-updates/20261010-134437-eef5a2b4/；同一release的manifest与源码/公开文件SHA均一致。仅重启公网应用，launcher PID12976变29748；supervisor PID35016、tunnel PID39608及favour网址保持。13:45经HTTPS首页、ready、health、knowledge stats均200，ready=true、health=ok、RAG=true、向量/BM25各785；匿名读取画像仍401。首页与发布文件文本一致，包含字段来源展示。单次本机知识预热约15.39秒，随后公网统计约0.70秒。使用发布副本纯摘要函数及SQLite只读核对仍为重庆待核对、年龄未填写、6人家庭；未改真实记录、历史报告或开发库，未调用模型，未借用登录会话验证真实聊天或浏览器交互。线上收据同目录online-check.json。

### OP-2026-10-10-005：确认已启动并提供当前公网入口

- **操作**：按用户请求只读查询public_server.py status，status=running、supervisor_alive=true、local_ready=true；应用PID29748、supervisor PID35016、tunnel PID39608仍在当前run中。
- **公网证据**：当前favour-telescope-guarantee-mirrors.trycloudflare.com经HTTPS访问/api/ready和/api/health均200，分别ready=true与ok=true，可以提供当前入口。没有只依据磁盘残留网址判断可访问。
- **范围**：服务已运行，此次未重启或修改应用、隧道、账号及用户数据；未调用模型或运行测试，仅追加操作记录。该网址仍为临时入口，后续重建隧道可能变化。

### OP-2026-10-10-006：Jev 增加绿色知识问答 Choice 并接入知识回答

- **目标**：按用户要求新增 `green_knowledge_qa`（绿色知识问答），与低碳出行规划、个性化家庭节能规划区分，避免将科普问题误导到补充家庭资料或实际规划。
- **实现**：jev.py 的共用 CRITERIA、分类说明、动作/意图映射新增该选项，映射为 general/explain/knowledge_query，复用现有近期对话、记忆及 RAG 回答分支。保留 explain 用于已有建议原因、假设和其他解释，减少两个选项的语义重叠。router 的执行记录新增中文标签，明确绿色知识规则允许调用 Jev；低置信、超时、禁用等仍回退同一知识规则。模型与明确规则的 domain/act 冲突时继续拒绝覆盖。
- **规则边界**：新增绿色主题与知识请求组合规则，位于规划与填槽前；“帮我科普”不因广义 PLAN 的“帮我”而被判成规划。明确制定/定制/生成等实际方案请求、带本人画像/我家情况/适合我家等个性化方案信号排除，保持规划入口；否定、假设、取消、历史追问及填槽沿用控制路径。双主题知识科普不再被前置多任务规则拆成两项规划。知识回答 act=explain 保留当前 active_domain、expected_slot、pending_tasks，不清空规划任务。
- **配置和文档**：生产非秘密配置已是 OpenRouter、typesafe/jev-1.13、active、hybrid，无需改密钥或开关。插件共用同一 CRITERIA，受保护的 /api/jev/status 新增 routing_choices，便于核对实际标签集合。docs/JEV_ROUTING.md 同步七项 Choice，并明确2026-09-29旧标签验收不代表新增项的效果已验证。
- **审查与踩坑**：①只加 CRITERIA 无效：原知识规则会提前返回，必须补 Jev 调用资格。②_jev(expected) 严格比较领域/动作，知识新规则统一 general/explain 才与新标签映射一致。③前置混合任务可能把“介绍节水以及通勤知识”拆成任务，新增知识早退。④宽泛“介绍/想了解”可能抢占本人画像方案，独立只读审查后补个性化方案排除。⑤首次文档补丁因上下文跨行不匹配失败，未产生文件改动，改为匹配实际标题。全部应用五文件和两份私有助手 AST 语法通过；未新增或运行测试，未发起真实 Jev/聊天模型请求，未据此宣称分类准确率提升。
- **发布**：2026-10-10 14:03，仅发布五个指定运行文件到既有 release 20261009-005809-c319d6；核对进程身份及原 manifest SHA，先备份、逐文件原子替换、最后更新 manifest。备份和部署收据在 .public-run/ui-updates/20261010-140322-ea4d6d09/。仅 restart-app，launcher PID29748变24352；supervisor PID35016、tunnel PID39608、run_id和当前favour临时HTTPS网址保持。开发NSSM未重启，data-dev/data-prod隔离、真实账号和历史报告不做迁移或直接修改；发布助手 model_calls=0、database_writes=0。应用重启仍有此前记录的内存聊天任务丢失边界。
- **追加发现和修复边界**：首轮线上检查错误假设匿名 /api/jev/status 返回401，实际公网网关统一隐藏内部接口并返回404，修正诊断和文档，未为检查而开放接口。查启动日志同时发现此前生产包缺少官方 TypeSafe 文档，jev_skill 插件已有 official_typeSafe_skill_missing；主聊天 Router 直接调用 jev.propose，不依赖插件注册，新增 Choice 已随14:03应用重启加载。将既有官方 SKILL.md 与 MIT LICENSE 补入同一发布包，五个代码文件复核不变；14:07补充备份在 .public-run/ui-updates/20261010-140726-bfe8ed7d/。public_server.py 的后续快照 ASSETS 加入 skills，防止未来漏包，八个 Python 文件 AST 通过。
- **重启保护与实际状态**：补文档后的第二次 restart-app 被已有每run三次重启保护拒绝，明确报告 nothing was stopped；未绕过计数保护、未重建隧道。当前主聊天新增 Choice 可用路径已加载，但旧进程此次启动时失败的 Jev 工具插件尚未重新注册；补齐的插件文档将在后续正常完整启动时使用。不能声称当前进程插件配置接口已注册，也没有把该依赖问题误判成主聊天 Jev 路由未启用。保留旧网址以避免无关入口变更。
- **最终线上证据**：14:09当前HTTPS ready、health、knowledge stats均200，ready=true、health=ok；内部 /api/jev/status 继续404。七个发布文件与源码及manifest SHA一致，CRITERIA包含七标签及 green_knowledge_qa；应用仍PID24352，supervisor/tunnel身份及网址保持。完整收据位于补充备份目录 online-check.json，明确 online_classification_verified=false、jev_plugin_loaded=false、插件依赖落盘且额外重启被保护拒绝。检查未发模型请求、未使用真实账号token或直接写用户数据库；新增分类效果需后续经用户要求进行真实样例验证。


## 2026-10-22：画像更新、重复补问与会话任务修复发布

- 依据：10月21日只读诊断，用户“修复解决/继续”授权；先保存 `docs/design/profile-context-implementation-2026-10-22.md` 再实施。
- 改动：多字段同步事实/估算来源与周期、真实提交回执、最新画像动态补问、方案先行与精算选填、会话task envelope和旧焦点隔离、一般行程与精确路线分开、画像刷新/同账号迟到/历史迟到保护、完整字段和未知/跳过展示；补齐只看不存顶层入口和临时参数收尾。
- 验收：相关528项，525 passed、3既有Jev opt-in skipped；真实隔离Edge9组通过。保存初次失败与修正，真实默认模型合成冒烟仅证明原目标/最新值可读，严格格式判false及限制未隐去。
- 发布：23项明确文件，约08:45发布到现有受管release；仅重启应用，保留固定域名、隧道和环境配置，生产用户资料未作批量修补。公网GET ready/首页/更新脚本均200，首页换行规范化后及脚本哈希与新版一致。
- 入口：https://greenagent.top/?v=20261022.1 。设计、测试、备份、发布收据、网络路径差异及回退见 [联合记录](operations/profile-context-repair-2026-10-22.md)，证据目录为 `docs/operations/evidence/profile-context-20261022/`。20题先导与RAG/Jev学习优化仍按原分步审阅安排，未借本次修复扩展。


## 2026-10-22：当前架构与主流Agent对照审查

先保存 architecture-audit-plan，再核对当前release、公开知识与同步任务聚合，读取五类框架官方资料并执行无副作用合成探针。已交付总报告、运行时/数据/官方来源专项、两张Mermaid源图、SVG/PNG及Canvas审查源。发现分支上下文/约数投影、工具信任与异常权限、任务持久化/幂等、会话保存回执、知识新鲜度/检索证据与质量门禁缺口；当日公共索引835块，家庭KG仍空，22日政策4试4错。已有并发/鉴权/画像保护与条件风险分别记录。未改运行代码、配置或生产数据，未部署；未跑负载或总体语义评测。详见[联合审查](operations/architecture-audit-2026-10-22.md)与[总报告](design/architecture-review-2026-10-22.md)。

## 2026-10-31：地图渲染失败根因与修复（禁用交互地图，固定静态图）

- **根因**：交互地图（高德 JS SDK）的 key 平台不匹配，经接口17出口实测 `regeo(JS key+jscode+platform=JS)` 返回 `status=0, infocode=10009, info=USERKEY_PLAT_NOMATCH`；而静态底图（REST key 的 `/v3/staticmap`）正常返回图片。但 `.env.prod` 里 `AMAP_JS_ENABLED=true`，`/api/map/config` 返回 `interactive:true`，前端 `travel-map.js` 在 `ensureAMap()` 成功后于 `complete` 事件里隐藏已渲染好的静态底图、切换为空白交互地图 → 表现为「地图渲染失败」。
- **修复**：`.env.prod` 的 `AMAP_JS_ENABLED` 由 `true` 改 `false`；`.env` 补一行 `AMAP_JS_ENABLED=false`（同一把坏 key）。纯开关改动，未改密钥/CLAUDE.md/权限；`map_config` 已支持该开关（部署 release `20261013-002655-93aa2b` 的 `maps.py` 含 `enabled = configured and …AMAP_JS_ENABLED…`）。
- **发布与验证**：`python scripts/public_server.py restart-app --ready-timeout 55` 重启应用（server PID 10820→12964，supervisor/tunnel/run_id/固定域名保持）。重启后本地 8001 与公网 `https://greenagent.top`（浏览器 UA）`/api/map/config` 均 `interactive:false, code=MAP_JS_DISABLED, static_map_available:true`；`/api/staticmap` 仍 200 image/png（110477 字节）；`/api/ready` 200。未新增或运行测试（纯配置改动），未用真实账号/私位。
- **遗留**：①`js_service_proxy`（maps.py）仍用裸 `urllib.request.urlopen`，未接 `amap_http` 接口17出口，交互地图即使启用 `/_AMapService/*` 也会 502——交互禁用后该路径休眠，本次未改。②本地 dev `.env` 缺 `AMAP_INTERFACE_INDEX`，8000 静态地图 502（非生产问题）。③前端「交互地图」按钮在 `interactive:false` 下变为空操作（点击仍走静态图），可选后续隐藏该按钮。
