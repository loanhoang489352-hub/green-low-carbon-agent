# 第66轮 可选graph失败语义修复

2026-11-14，对应[设计](../design/agent-graph-failure-semantics-loop66-2026-11-14.md)。已实现并隔离验证，未部署；release_eligible=false。完整图工作流/节点/真实provider的验收另待，主会话负责统一候选与共享台账。

## 真实复现与改动

首次未改源的直接LangGraphAgent.chat合同：受控invoke抛ValueError，实际被转成error响应，无异常向上传播，红测试保存于red.log。另复制当前src与公开测试/配置到独立before-project，再只覆盖本轮前core/langgraph_agent，带源码路径绑定执行真实增强入口；受控invoke抛异常，实际Run终态done，新增失败断言真实复现（before.log/XML）。同一测试的修后Run/command均failed/result_hash NULL。

`langgraph_agent.py`新增固定GraphExecutionError/code=GRAPH_EXECUTION_FAILED；普通调用或响应构建异常只记录类型并抛固定公开错误，不外露异常原文。JobCancelled/asyncio.CancelledError/RuntimeLimit裸抛同一对象。core仅修改`_chat_enhanced_impl`中的graph适配：intent=error、metadata带error键或非字典先失败，先于trace成功、assistant state追加、推荐/伪计划展示。正常字段与RAG适配保留。第62轮其余core方法及第64轮commands/context/journal保持。

本轮前langgraph_agent与实际release字节相同：SHA bb59288fd741f5571fcf235b9f3e66d68d39de27d3b8952e4a70489d603d3312。它不在第61轮原71目标，整合时须显式增加第72目标；不能假装原清单已包括。core方法AST比较只`_chat_enhanced_impl`变化。

## 验证

`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop66/run.py before`：独立旧两源一项真实行为红，Run done反例。

`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop66/run.py final`：169项全过、0失败/跳过，35.62秒，1既有utcnow弃用警告。包括14新graph普通/legacy/malformed/控制异常/正常与幂等合同，加62/64/8/9/58/49相关回归；9620次隔离SQLite连接，越界/外网尝试0。直接与增强入口三种控制异常均验证原对象身份；失败命令不能重执行，正常graph首答重放相同且Run done；中断保存58原义和waiting封存继续通过。首10项专项通过后新增4项真实入口与控制场景，没有新增实现回归失败。

[结果与源码SHA](evidence/architecture-loop66/result.json)、[最终审计](evidence/architecture-loop66/final-boundary.json)、[证据SHA](evidence/architecture-loop66/sha256.json)。core最终4dd3116af6ad3e78222bc48fc25f74550430c0de0d9f563879381824ea9e80dc；graph最终72ecfe33f51df958d663c0e9688e93f4ac4437e4b261139912c369057e225243。

## 部署与范围

没有生产库、配置、服务控制、迁移、部署或真实模型/地图请求。没有更改chat_stream、图节点、规划策略、检索/Jev参数。测试以真实chat适配和持久Run/command为被测主体，graph.invoke受控；不能声称完整StateGraph生成或真实provider已通过。第65轮直接HTTP图流入口由其单独门禁处理，本文不重复计为验收。

限定回退副本在.dev-run/architecture-loop66/before；整体协议发布回退仍需主会话按停写/兼容方案审查。后续将本轮两源/测试纳入受控依赖候选，保留第62/64/65修订与全部生产非目标，不单独热换core。
