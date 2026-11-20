# Loop第三轮：共享运行上下文与取消边界

日期：2026-11-01，Asia/Shanghai。按持续loop承接第二轮A11实际能力观测，转入A01/A03共享执行基础。先读四份入口文档并写[本单元设计](../design/agent-run-context-2026-11-01.md)，再实现。**工作区与独立actual-release候选相关验收通过，未发布；A01/A03仍只完成一部分。**

## 实际改动

- 新`agent/run_context.py`通过ContextVar为增强聊天及core直接ReAct入口提供一次运行ID、账号/会话边界、协作预算与取消标志；嵌套领域调用复用，跨账号/已绑定会话拒绝，结束/异常/停止后始终reset。账号串行锁仍在外层，执行预算不含排队等待。
- core增强入口在实际_manage_conversation后绑定cid，start_new不承接旧cid；家庭、日程、导航与可选ReAct在同一增强轮次共享当前RunContext。最终metadata新增仅含run_id/状态/预算/计数范围的run摘要，不向模型添加用户身份/消息/异常或定位。
- RunBudget保留原默认120秒/8工具/7模型入场预算，新增可选cancel_event；停止检测抛原JobCancelled(BaseException)，不会被普通Exception模板降级吞掉。ReAct使用核心传入的同一budget，直接run_react_loop原显式预算语义不变。
- 接线领域入场：旅行候选模型、一次日程核验/导航查询、家庭模型解释/行动选择；journey原子HTTP保留原更紧预算并检查父时间/停止。**计数只是已接线逻辑调用admission，不是全部Jev/普通问答/SDK重试或费用统计**，摘要有明确范围。
- 任务state写入前、家庭plan保存前、最终对话保存前及返回结果前checkpoint；家庭真实客户端返回后再检查。受控模型在返回时触发停止，后续计划和对话不会继续保存/发布。已经在停止前提交的用户确认画像或任务初始状态不回滚，正在运行SDK不强杀；目前不是跨库事务、数据库CAS或持久化Run。

## 验证

新增`test_run_context_20261101.py`共15项，验证嵌套复用、账户/会话隔离、新会话、初始停止、预算不能重置、父时间耗尽、线程隔离与既有工具池ContextVar传播、取消前任务save不开库、无envelope仍拒跨账号；实际增强旅行复用一次run、候选生成后停止不查地图不存对话、家庭模型返回时停止不存计划/对话，以及ReAct停止后不调用模型。

首组工作区命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_run_context_20261101.py tests/test_tool_runtime_logic_20261023.py tests/test_energy_llm_budget.py -q --junitxml=.dev-run/architecture-loop-20261101/cycle3-initial.xml
```

结果75通过、0失败（含55项原工具运行合同及5项家庭模型预算），3.54秒；与后续联合结果不相加。测试全部隔离合成数据和受控模型/工具，未发真实provider请求。

按[build_candidate.py](evidence/architecture-loop-20261101/build_candidate.py)从当前actual-release复制src/web/config/plugins/knowledge_base，overlay累计10白名单应用文件（A11五项+A01/A03五项，4新增），复制测试与pytest配置，只建空候选data目录，不复制用户数据库。core、journey已有本批19文件修复保留；工具runtime/demand相对release差异仅本轮新增取消检查，没有混入其他dirty改动；因子配置保持。

独立候选运行上述新模块、第二轮两组能力测试及此前26模块旅行/家庭/上下文相关回归，共30模块：**731项=727通过/4跳过，0失败，27.53秒**。XML见[联合候选](evidence/architecture-loop-20261101/cycle3-candidate-tests.xml)。4跳过仍是旧1高德/3Jev真实可选接口，不算通过。原627通过只作为此次组合中的回归，不与本轮727相加，也不能代表推荐质量或真实用户收益。

命令形式：在`.dev-run/architecture-loop-20261101/candidate`用项目venv的pytest，测试集为之前最终26模块，加`test_run_context_20261101`、`test_tool_runtime_logic_20261023`、`test_capability_readiness_20261031`、`test_capability_observation_20261031`，输出`../cycle3-candidate-tests.xml`。localhost能力/并发测试按正常权限执行；没有新增外部模型或地图验收授权。

## 实际边界、部署和下一步

候选源/改前SHA及差异：[candidate-sources.json](evidence/architecture-loop-20261101/candidate-sources.json)、[candidate.diff](evidence/architecture-loop-20261101/candidate.diff)。所有线上白名单文件SHA仍等于构建时基线，新增模块尚不在线；**未改生产数据、schema、配置、隧道或重启计数，没有发布**。与A03持久化/提交合同形成可验收阶段后再限定发布，不每轮辅助模块单独重启。

A01仍未完成领域处理器拆出与共同propose/execute/validate/revise接口；A03仍未完成持久化Run/步骤、数据库版本比较、命令幂等及中断恢复；通用问答/Jev和SDK内部重试尚未全部纳入admission统计，部分完成/等待用户的持久化状态仍待实现。直接HTTP实验性`/api/agent/react`自建循环也未完全迁入共同入口，不能把core.chat_react装饰器说成所有API均统一。已接线取消只在明确checkpoint生效，不能说取消会撤销先前提交。

下一单元优先A03持久化版本与提交语义，再推进A02结构化日程和A01领域执行抽取，保留既有保护。20题先审、真实模型旧4次额度耗尽及自然人实测依赖不变。回退只撤销本轮core/demand/journey/tool_runtime增量与run_context模块，保护A11及其他dirty代码；没有线上变更所以本轮不执行线上回退。

结构性结果：[cycle3-result.json](evidence/architecture-loop-20261101/cycle3-result.json)。源与结果SHA见[evidence-sha256.json](evidence/architecture-loop-20261101/evidence-sha256.json)。心跳继续，无需用户当前操作，不将局部通过标记11项完成。
