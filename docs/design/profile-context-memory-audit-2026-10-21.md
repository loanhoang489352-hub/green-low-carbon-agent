# 画像与上下文故障：会话、记忆和缓存只读审计

日期：2026-10-21，Asia/Shanghai。依据[先行诊断方案](profile-context-incident-2026-10-21.md)。本协作任务未读取生产真实对话或画像内容；只读当前托管release的代码及公开运行目录元数据。以下区分代码可见机制、风险路径和需要真实反例的因果判断。

## 1. 版本与调查范围

`.public-run/release.json`指向`D:/green-agent/.public-run/releases/20261013-002655-93aa2b`，生产数据目录为`D:/green-agent/data-prod`。release目录名称不能替代已同步文件版本；本次实际比对11个相关文件，release与工作区SHA256均一致。

- `src/agent/core.py`：`2d6958396cc7d43bb58935f7974de70025562fd1a9a93edbb22b17384524d239`
- `src/agent/conversation_store.py`：`238a9f613f2be23c5f63513efec7d453116e7527f25ea06151d44bbced82bc33`
- `src/memory/short_term.py`：`a299fdc5d1cca4e611a05af5ca985ffb7049a57f92e31778dd35b7d28b8ca88c`
- `src/agent/context_compactor.py`：`5146c83bc093a2bca497aa3172e412c68c80869855551c7bdf56be31c29510d5`
- `src/agent/routing/demand.py`：`e298ee24284726880d2eb17f47391978e0daefe017299a5e81bff1bc587ec63e`
- `src/agent/routing/state_machine.py`：`e0fdd868ed8095f9596dde4ad535cc2c3ca80e0dee3eda465996b6d3967093b9`
- `src/agent/routing/router.py`：`875d1f3c6366bedaa9cad249cf2766bea8f87925c0c53e128af723cd3cc38d55`
- `src/agent/energy/intake.py`：`25e9692df426c712c82eeb08e81e80174c0bf7dbede74bac89d8688c4999fcea`
- `src/agent/cache/query_cache.py`：`68ed0849c4a754457e35deb743707879b9b666b65294e3eeae353a85b6fd5efe`
- `src/memory/working.py`：`039c2790f77dde9734b712f84a659d0330351fc970397ba24f40c97846abd06e`
- `src/llm/client.py`：`f59a8dbb552245887fd6963c49eb6651aeb3eedd6cb86261074801fc88c56937`

只读核对采用`Get-Content`、`rg`和`Get-FileHash`，未初始化生产模块、模型、数据库或付费API；没有改动代码、数据、索引、配置及服务。旧477项回归不作为本轮问题已解决的证据。

## 2. 消息实际保存和绑定机制

`core.py:497–591`的`chat_enhanced`先调用`_manage_conversation`确定会话，将metadata绑定当前user_id。读取持久化短期历史；为空时才迁移同一`(user_id, conversation_id)`的旧`dialogue_state.recent`。主处理成功返回后，wrapper对所有早返分支统一检查并补存原始用户消息和最终回复。正常返回的问卷/模板分支并非天然不保存。

`_save_conversation`在`:3348–3355`显式绑定用户，再追加一条user、一条assistant。`ShortTermMemory.add_message`更新内存缓存并写穿SQLite，单会话只留最近50**条消息**，不是50轮；TTL为7天。初始化时从SQLite加载完整缓存，正常`get_conversation_history`读本进程内存副本。数据库写失败只warning、方法仍返回True，外层“已保存”trace没有检查持久化收据，存在对失败过度宣称的工程缺口；本轮未证实生产有该失败。

`ConversationStore`是内存元数据单例；持久化历史由STM承担，不能把单例不持久化误判为所有消息不持久化。会话和画像有不同生命周期，删除/截断历史不自动删除已确认画像。

`_manage_conversation`在`:3074–3103`保留兼容行为：调用方既不传conversation_id，也不传start_new时，会按账户寻找最近STM或dialogue_state会话；只有明确start_new且未带旧ID才强制新会话。因此“新打开页面应新会话”是否在实际请求满足，必须核对前端请求参数，不能单看后端函数默认值判断。DialogueStateStore按账户+会话隔离，但本身未见TTL清理；它可作为旧会话查找兜底，与STM的7天TTL并非同一保证。

## 3. 问卷状态与原始请求的两个具体缺口

### 3.1 静态队列未随实时画像刷新

`intake.py:79–122`的`compute_intake_queue`依据当前HouseholdProfile计算缺项。`core.py:1848`附近仅在首次`_handle_energy_planning(auto_intake=True)`时计算队列，随后`_start_energy_intake`保存`queue/index/collected`。

`_handle_energy_intake_answer`读取当前题，`:2164`附近会refresh画像；但只处理当前题对应值。`_next_intake_response`在`:2198–2216`直接将index加一并提出静态queue中的下一题，没有按最新画像过滤已知/已跳过的后续字段。因此一轮话若同步补充多个后续字段，顶层事实提取可以已保存，旧队列仍可能继续问已经知道的字段。它是一条代码上清晰存在的重复追问路径，是否解释本次截图仍需与真实消息顺序、确认字段和队列快照对照。

这不是“异步更新画像必然延迟”的结果：`core.py:675–690`的明确自述提交在本轮意图路由与问卷处理之前同步执行；异步Wiki总结是另一层。

### 3.2 没有受保护的原始任务目标

`_start_energy_intake`只保存队列/索引/已收数据，不保存原始用户目标、约束或输出要求。队列结束时`_next_intake_response`在`:2222`附近以`message=''`重新调用规划；跳过分支传的是本轮“跳过”等控制短句。虽仍会读取家庭画像和最近历史，原始请求只能通过这些间接路径恢复。

`routing/demand.py:88–89`在act=plan时保存`last_requests`，但问卷完结并未将它作为本轮规划message恢复；`state_machine.py:76–88`的“继续节能”也明确将energy需求改为通用“请按当前画像继续家庭节能规划”，没有直接沿用原任务文本。若用户原始要求是“只改照明”“低预算且别影响睡眠”等且未进入确认画像/有效摘要，就存在目标丢失风险。

不能据此断言每个八题问卷后原问题必然消失：短输入有可能完整进入摘要，模型也可能正确利用历史；缺口是任务目标没有独立稳定保存和重放契约，需要合成/真实反例验证。

## 4. 上下文预算：不是简单最近十轮

`core._recent_conversation_history`读取至多50条STM，再交给共享`prepare_history`：默认最近3轮，历史预算1600估算tokens。不是简单拼最近十轮。近期user/assistant成对保留；过长消息保头尾并有省略标记；更早内容由确定性的用户摘录筛选组成，最多16候选，摘要预算最多总预算的三分之一（常规533），每条摘录预算100。不是LLM语义总结，不能保证保留所有条件/指代。

`llm/client.py:2148–2155`再次通过共享契约装配历史，然后**完整追加本轮user_message到最后**。未发现旧版单纯`[:N]`截掉本轮末尾问题的退化。family-energy解释适配器也将近期history与生成的本轮解释任务传入模型。

`routing/demand.advance_state`自身还将recent限制为6条、每条当前输入1000字符；标准主入口下一轮又会用STM准备历史覆盖recent，因此不能把这6条截断当作所有正常对话历史都被永久截掉。但路由器`router.py:182`只取state.recent最后6条；Jev又取最后4条、每条前1000字符，可能与最终回答模型看到的摘要不同。若早前摘要在首位，路由器截尾时可能没收到它；路由正确性与最终回答上下文需分别核验。

## 5. 账户工作记忆与跨会话边界

`memory/working.py`按user_id共享workspace，默认24h清理，最多50key；`snapshot_for_prompt`按重要性/时间取前10项，每项值前200字符。它不按conversation_id筛选。`memory/consolidation.py:245–283`还会把最近assistant摘要存为`conversation_focus:<cid>`和账户级`current_focus`。

新建会话的`_manage_conversation`未清空工作记忆；`build_chat_prompt`将workspace以“当前工作记忆上下文（目标/焦点/未完成项）”加入system。这可能使旧任务焦点在新会话进入提示，不应把所有工作记忆都当最新用户指令。不过它不会自动把旧`energy_intake`移入新会话，因为问卷状态仍按账户+会话存。真实是否受旧current_focus影响，需要只读检查相关key的类型/时间/会话归属以及实际prompt链路，不能仅凭机制认定本次发生污染。

确认画像跨会话复用是用户要求，不宜为了清旧任务而清空长期事实。候选修复应将“确认事实”与“当前任务”分开过滤，并给任务添加会话/版本/状态和恢复条件。

## 6. 缓存：不能作为截图补问的首要解释

当前QueryCache为version=3，默认TTL3600秒；键包含规范化完整问题、用户、语义画像和显式上下文指纹。指纹包括历史、会话ID、选定任务字段、模型元数据、Wiki、RAG及工作记忆参数。相比旧只看query/部分画像的实现，已有明确隔离。

更关键：家庭节能/问卷分支在`core.py:824–878`已早返，不经过`:1168`以后通用LLM响应缓存。故截图显示静态问卷补问，不应优先归因通用QueryCache旧答案。后续若要验证其他知识/建议回答缓存，应核具体入口及key，而非泛称所有回答来自缓存。

仍有局部可审改进：调用`build_cache_profile(...working_memory=recent_memories)`传的是该处长期召回资料，后续回答又可能单独读取workspace的`working_memory_text`，两者不完全相同；仅workspace任务焦点变化可能没有独立进入key。但这不是当前intake分支根因的证据。

## 7. 下一步验证和设计建议（均未实施）

优先让主任务将真实反例转为必要脱敏事件序列：确认同一账户/会话；已发送字段在本轮同步提交收据是否存在；家庭快照和通用画像是否一致；静态queue是否还含已知字段；问卷结束时原目标是否保留；trace实际走的是问卷、模板或LLM。

建议先做三个隔离合成反例，不读取或复制真实私密数据：

1. 问卷首项回答同时包含三个后续字段，下一轮只问仍未知字段；既检查数据已提交，也检查不重复问。
2. 原始请求含一次性约束，经过长补问、跳过、暂停/恢复后仍带相同任务ID和要求；不能依赖摘要碰巧保留。切换新会话时不自动恢复旧任务。
3. 新会话确认事实照常可用，但旧current_focus/问卷不能接管；给路由器和回答模型记录无原文的预算/证据来源指标。

建议设计目标为原始任务状态独立持久化、按已保存事实动态过滤补问、事实写入收据及失败提示、近期历史与任务摘要分工、工作记忆的会话任务隔离。先由主任务综合真实反例和其他专项证据，再形成修复方案，不凭本审计自动更改参数或发布。

本协作任务只新增本文；20题复核阶段另已保存`docs/evaluation/pilot-20-20261015/independent-review.md`，未扩题。生产原始对话审查由主任务负责，当前没有本次模型评测、修复测试或发布结果。
