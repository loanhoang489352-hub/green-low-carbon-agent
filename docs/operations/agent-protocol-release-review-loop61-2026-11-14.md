# 第61轮完整协议候选只读发布审查

2026-11-14。核对冻结候选，不修改产品、候选、共享台账或生产；62/64修复尚待主任务移植，不将冻结候选中的旧窗口重复报告为新回归。

## 真实范围与保持证据

只读SHA计算：`candidate-sources.json`的71目标全部与实际候选匹配；相对当前实际release，65目标有差异，6目标字节一致（capabilities/startup_observations/capability_probe、agent initializer、conversation_archive、public_plan_reference）。在src/web/config/plugins/knowledge_base五目录按构建器同样排除pycache/pyc后，**629个非目标文件全部保持**。没有执行或读取生产DB/配置秘密值。

## 确认结论

1. `candidate/src/main.py:180`和`:281`不再调用第47轮legacy启动拒绝器；线上相应守卫原在main.py:182–184及:286–288。移除这一“旧执行器专属”阻断本身合理：新core增强入口`:505–507`依次有idempotent、serialized、scoped Run包装，RunJournal会创建/读取新协议。`server/execution_downgrade.py:1–5,98–108`明确只适用legacy，不能把它无条件留在新执行器导致已有任意Run数据就永远无法启动。**这不构成新版兼容或发布许可**，尚需所有可到达入口统一与真实停写/备份/回退闭包；不能以删除阻断替代上述验收。

2. **实际HTTP入口仍有绕过**：`server/routers/chat.py:114–131`的 `/api/chat`直接调用`agent.chat`；`core.py:2702`的基础chat没有Run/command包装，可继续触发旅行处理。`chat.py:259–342`的`/api/agent/react`直接调用`run_react_loop`；`:345–400`的`/api/chat/stream`直接调用LangGraphAgent.chat_stream（或嵌套agent的chat_stream），没有经过enhanced包装。`:720–724`的bounded_turn仅提供并发串行/门禁，不能提供持久command/Run及统一预算。路由仍在`:731,784–797`鉴权注册，具有实际可达性。最小接线或明确能力未就绪拒绝需另设计后修改，不能把非主UI路径忽略为“未启用”。

3. **不误报enhanced内的分派**：`core.py:1116–1128`从增强入口进入ReAct或graph时，外层Run仍存在。`run_context.py:204–213`明确复用当前Run，`core.py:1719`的chat_react再装饰也不新建Run；`tool_dispatcher.py:257`经ToolRuntime，core ReAct`:1875`传入当前budget。`core.py:578–579`与graph/nodes.py:574–584的defer机制使嵌套graph不重复STM写。不能将这些链路一概描述为完全绕过。

4. 可选graph仍有额外失败语义疑点：`langgraph_agent.py:117–134`捕获graph.invoke普通Exception后返回intent=error、metadata.error；`core.py:1128–1147`适配时只读取metadata.rag_context，并未显式把metadata.error转换为model.success=false或Run失败。外层`run_context.py:220–229`的partial判定不按intent=error判断。此处需用独立实际graph异常合同验证；不能仅以外层Run存在证明错误语义完整。持久取消/预算检查是否重新抛出应分别判断，不由该静态发现推断全部控制异常必被吞。

5. **当前质量门禁不允许仅凭2717项工程测试限定部署整套71目标**。`evaluation/agent_stage.py:77–91`声明controlled_transport、rules、Jev off、retrieval disabled_optional、core，以及六项pending：真实provider JSON/新预算、独立质量、画像Wiki/Jev对照、旧浏览器超时根因、graph/react、带检索正常启动。`:156–162`始终输出release_eligible=false；`tests/test_agent_stage_tasks_loop11.py:51–53`实际强制USE_LANGGRAPH/USE_REACT=false。正常启动binding测试只证明版本变更使证据过期（test_stage_startup_binding_loop38.py:45–63,135起），不能替代真实带检索冷启动。需要补验对应范围或另定清晰较小发布目标，不能修改门禁字段假装已完成；未审20题/真实模型新预算依旧保留。

以上是当前冻结快照的静态证据；没有将静态疑点当已复现测试或线上故障率。主会话正在全量工程验收，结果由其独立记录。后续第65轮专门处理HTTP执行入口闭包，第62/64轮负责已知载荷与终态窗口；此记录不改变任一项部署状态。
