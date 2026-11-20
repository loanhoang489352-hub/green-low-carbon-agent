# 主流 Agent 架构官方资料与适用边界

检索日期：2026-10-22。用途：支持本项目架构核查和论文资料留痕。依据为实际打开的官方文档；这是框架设计对照，不是市场占有率排名，也不推断商业聊天产品的私有内部实现。本文件不改变运行代码、配置、生产数据或部署。

本项目现状及缺口必须由本地代码/发布核验另行证明。下文“启示”是从官方设计归纳的建议，不等于本项目已经具备相应能力，也不意味着应整体迁移框架。在线文档会演变，实际实施时还需固定 SDK 版本、存储适配器和运行环境。

## 1. LangGraph / LangChain：编排运行时和 Agent 抽象分层

- 执行：LangGraph 是低层、有状态编排运行时，可在同一图中混合确定性代码和 LLM 步骤。LangChain 提供更高层的模型、工具和 Agent 循环；LangSmith 是另一个负责观测与评测的平台。三个名称不能混作一个默认部署组件。[官方概览](https://docs.langchain.com/oss/python/langgraph/overview)
- 记忆：checkpointer 保存单个 thread 的执行状态；Store 保存跨 thread 的应用事实、偏好或共享知识。框架不要求用 Obsidian，也不保证“保存全部历史”就有正确的上下文选择。[持久化](https://docs.langchain.com/oss/python/langgraph/persistence)
- 恢复与并发：检查点可回放，但回放之后的节点会重新执行模型或 API 调用；因此业务副作用仍需应用级幂等。`exit`、`async`、`sync` 三种 durability 模式提供不同的崩溃窗口与延迟取舍。SQLite 与 PostgreSQL 适配器是不同的部署选项，安装库不代表已配置持久化。[检查点与 durability](https://docs.langchain.com/oss/python/langgraph/checkpointers)
- 工具与人工：支持人工中断/恢复；工具定义、网络权限、敏感操作批准规则仍需应用明确设置。LangGraph 自身不是所有外部 API 的授权代理。[概览](https://docs.langchain.com/oss/python/langgraph/overview)
- 可观测与评测：LangSmith 可跟踪运行、定位问题及组织评测；需要启用和接入。使用 LangGraph 不代表已经收集到足够的语义质量证据。[LangSmith Observability](https://docs.langchain.com/langsmith/observability)

对本项目的启示：统一“每会话的任务状态”与“跨会话画像事实”的合同，比再加一层聊天摘要更重要。优先明确唯一生产编排入口、状态版本、失败恢复和副作用幂等，是否迁移到图运行时可后续决定。

## 2. OpenAI Agents SDK：应用内 Agent 循环与可恢复审批

- 执行与部署：SDK 运行在开发者应用内，负责 Agent 循环、工具调用和编排；部署、工具实现、状态存储和批准决策由宿主应用管理。它与 OpenAI 管理的 Agents API 是不同产品，不能把后者的托管恢复能力自动算给 SDK。[官方概览](https://developers.openai.com/api/docs/guides/agents/sdk)
- 上下文：Session 可以装载/保存多轮历史，也可采用显式输入列表或服务端会话策略。运行支持异步调用和流式事件；Session 历史、运行状态、结果是不同的接口对象。[运行与续接](https://developers.openai.com/api/docs/guides/agents/running-agents)
- 工具与观测：有函数工具与 MCP 接入；本地/私有 MCP 由应用负责连接、过滤、批准和网络边界。追踪记录用于调试并可进入评测流程，不能用“有 trace”代替准确率评估。[集成与观测](https://developers.openai.com/api/docs/guides/agents/integrations-observability)
- 守卫与人工：输入/输出/工具检查和人工批准是两类控制；批准返回 interruption 与可恢复 state，应批准或拒绝后恢复同一运行。长时间审批需序列化保存 state。阻塞守卫与并行守卫有风险/延迟取舍。[守卫与人工审核](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals)
- 评测：官方提供面向 Agent workflow 的评测入口，需开发者准备场景、数据和判分，不是 SDK 自动证明业务正确。[评测工作流](https://developers.openai.com/api/docs/guides/agent-evals)

对本项目的启示：将“用户输入补充”“等待批准”“模型/工具失败”“任务完成”建成不同运行状态；持久会话不等于持久执行队列。无需为了家庭节能计算而开放任意工具执行。

## 3. Google ADK：Runner、事件、Session 与服务分离

旧入口 `google.github.io/adk-docs` 在本次读取中重定向到官方 `adk.dev`；下列使用最终可读链接。

- 执行：Runner 协调 Agent 和后台服务，Event 表示用户输入、回复、工具等事件。提供顺序、并行、循环工作流及动态路由；也有长期运行工具接口。[技术概览](https://adk.dev/get-started/about/)
- 记忆：SessionService 管理一次会话状态，MemoryService 提供跨会话记忆能力。数据库会话服务需要显式数据库及异步驱动；页面还说明同会话进程内锁、部分关系数据库的行锁，不能由“async”推导出多副本写入安全。[会话及并发](https://adk.dev/sessions/session/)、[Memory](https://adk.dev/sessions/memory/)
- 工具与人工：支持 MCP、自定义函数工具和 action confirmations；确认响应必须关联正确的调用/运行。**当前官方 action confirmations 页仍列 DatabaseSessionService 与 VertexAiSessionService 不支持该功能的限制**，因此不能把“数据库会话+人工批准”未经组合验证就当已可用。[工具确认及限制](https://adk.dev/tools-custom/confirmation/)
- 取消：有运行取消接口，但应区分取消运行与停止所有底层外部副作用，具体工具是否可中断需单独验证。[取消运行](https://adk.dev/runtime/cancel/)
- 评测：官方要求同时评估最终答案和工具轨迹，并支持多轮场景；任务成功率、工具质量、token/调用数/耗时属于不同维度。[评测方法](https://adk.dev/evaluate/)

对本项目的启示：明确 Session/Task/Event/Memory 边界，并测试同一会话的并发写入、取消后回写、重启恢复。画像写成功、Wiki摘要成功、页面刷新成功应有各自状态与证据。

## 4. Microsoft Agent Framework：有类型的执行器和明确工作流

- 框架关系：当前官方将 Agent Framework 称为 AutoGen 与 Semantic Kernel 的直接后继，结合前者的 Agent 抽象和后者的会话、类型、中间件、遥测，并新增显式工作流。不能把其描述为对两个旧框架的非官方包装。[官方概览](https://learn.microsoft.com/en-us/agent-framework/overview/)
- 执行：支持图工作流，执行器、边、事件、共享状态为一等对象；Python 函数式 API 在当前文档中仍标为实验性。并行边和 fan-in/fan-out 表达的是任务并发，不自动提供整个网站的容量治理。[工作流概念](https://learn.microsoft.com/en-us/agent-framework/concepts/workflows/)
- 持久与人工：检查点可保存执行器状态、待发消息、共享状态和待回复请求。内存/文件/分布式存储具有不同持久边界，必须显式选择。人工交互通过 request/response 暂停并恢复，审批与普通自由输入并非所有编排模式都自动兼容。[检查点](https://learn.microsoft.com/en-us/agent-framework/workflows/checkpoints)、[人工交互](https://learn.microsoft.com/en-us/agent-framework/workflows/human-in-the-loop)
- 工具与记忆：提供工具/MCP、会话、context provider 和 middleware 抽象；领域事实结构、权限和长期记忆治理仍由应用定制。[官方概览](https://learn.microsoft.com/en-us/agent-framework/overview/)
- 观测：工作流发出运行、执行器、边投递的 spans/事件；需配置采集与导出。敏感原始内容应单独控制，不能默认把对话、地址或画像写入外部追踪。[工作流观测](https://learn.microsoft.com/en-us/agent-framework/workflows/observability)

对本项目的启示：先统一每步骤的类型合同、状态和失败分类，再考虑多 Agent；应能解释一次回复在哪个节点耗时、采用哪个依据、哪次保存失败。

## 5. Dify：应用平台、可视工作流与知识治理

- 层次：Dify 是应用平台，不仅是一个 Agent 循环 SDK。Workflow 为一次输入到结果的流程；Chatflow 为每轮聊天执行流程。节点可组合模型、检索、代码、条件与工具。[Workflow / Chatflow](https://docs.dify.ai/en/cloud/use-dify/build/workflow-chatflow)
- Agent：Agent 节点可在流程局部让模型选择工具；经典策略包括 function calling 与 ReAct。可视流程不意味着每一步都由 LLM 自主规划。[Agent 节点](https://docs.dify.ai/en/cloud/use-dify/nodes/agent)
- 知识：有文档/块管理、元数据过滤、检索测试；高质量索引可选择向量/全文/混合。重排模型是需配置的可选项，官方当前页面明确默认关闭；混合融合也可用权重方案。因此“用了 Dify”或“用了混合检索”都不能推出“用了神经 reranker”。[知识管理](https://docs.dify.ai/en/cloud/use-dify/knowledge/readme)、[索引与检索配置](https://docs.dify.ai/en/cloud/use-dify/knowledge/create-knowledge/setting-indexing-methods)
- 人工：Human Input 节点提供等待、决策分支和超时策略；审批渠道和触发方式存在具体限制，需按实际使用方式核验。[Human Input](https://docs.dify.ai/en/cloud/use-dify/nodes/human-input)
- 观测：可查看节点级轨迹、token、延迟、错误、反馈与标注；完整日志可能包含用户隐私，保留和删除策略是单独责任。[Logs](https://docs.dify.ai/en/cloud/use-dify/monitor/logs)

对本项目的启示：值得借鉴可视化运行轨迹、显式降级分支、可审核的检索配置、来源元数据与知识新鲜度；整体迁平台需迁移现有家庭计算守卫、账户、画像事实和 Wiki 协议，当前没有证据证明收益大于成本。本次未核实 Dify 自部署 worker/队列细节，不能据此宣称任意 Dify 部署已解决本项目的高并发问题。

## 6. 架构原则和对本项目的五点建议

Anthropic 官方将固定代码路径编排的 workflow 与由 LLM 动态控制步骤的 agent 区分，并建议从满足需求的简单方案开始。该文章发布于2024年12月，其页面也提醒工具生态已变化；这里只引用设计原则，不用作2026年SDK产品能力清单。[Building effective agents](https://www.anthropic.com/research/building-effective-agents)

1. **保留受控的混合架构**：低碳因子、单位换算、节能计算、身份和保存规则适合确定性代码；理解需求、提炼建议适合 LLM。自主程度应按任务选择，多 Agent 不是必需项。
2. **统一任务状态与恢复语义**：规定 run/task/conversation/user 的关系和版本；完成、暂停、等待补充、失败、取消不能用一个布尔值表达。检查点与副作用幂等分别验收。
3. **区分画像事实和生成记忆**：单会话状态与跨会话已确认事实分开；生成摘要/Wiki是派生材料，需来源、时间、状态、冲突与删除传播，不能静默成为事实真值。
4. **分清异步和容量**：异步 SDK、后台线程、持久队列、多副本安全是不同能力。应先定义并发/排队/超时/取消/重试预算与服务目标，再选队列、数据库或框架。
5. **建立轨迹与质量闭环**：最少记录脱敏 request/run/task 关联、阶段耗时、检索及模型版本、保存回执和失败原因；另用用户审核的多轮题、证据与规则评估行为效果。工程回归通过数不能当自然语言问答准确率。

以上五点是跨来源归纳的设计判断。是否为本项目“已确认纰漏”，应以主架构审计中的本地调用链与证据为准。

## 资料使用限制

- 未研究或推断 ChatGPT、豆包、通义等闭源客户端内部实现；也没有获得真实市场份额统计。
- 官方支持的功能不代表当前项目已接通，也不保证不同 SDK 版本、语言和存储后端之间全部兼容。
- 未运行任何框架比较基准，不能据此给出准确率、吞吐、时延或费用排名。
- 本次仅写入研究资料；未安装上述框架、修改 embedding/rerank/TopK、变更画像机制或重启应用。
