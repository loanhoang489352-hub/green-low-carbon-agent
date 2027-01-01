# 当前记忆系统、规划与上下文工程只读核查

日期：2026-11-29。对应[核查范围](../design/memory-context-explanation-2026-11-29.md)。本轮仅说明与归档，产品/生产数据/配置变更0，部署0，模型/地图/外网请求0。

## 核查依据与版本

先读 PROJECT_MEMORY，核对11月7日历史保留、11月23日上下文研究与11月25日现行发布记录，再检索实际代码。指针所选 release 为 `20261120-222250-7dff60`；25个记忆、上下文、规划、反思、画像/Wiki及调度源码与工作区逐字节一致。证据见[evidence JSON](evidence/memory-context-explanation-20261129.json)。没有重新验证服务进程、健康或自然人效果。

发布配置文件中 USE_REACT=true、USE_LANGGRAPH=true，Wiki enabled=true/mode=llm_wiki；这仅为配置文件观测，不冒充读取运行进程环境。core先匹配领域早返，再对advise/greet优先选择ReAct，未选择时才考虑LangGraph。不能把每次增强聊天都描述为LangGraph或每次都反思。

## 记忆的实际组织

- 短期：DATA_DIR/short_term.db，conversations每会话一条JSON payload，conversation_meta保存owner/累计计数/时间。逻辑粒度为单消息role/content/timestamp/metadata；完整一轮可原子追加。完整归档不按50条截断，热缓存50条，STM派生工作窗口10条（通常5轮），归档180天未活动清理；单会话16MiB容量，超限拒绝新提交。ConversationStore的7天仅为另一份活动元数据缓存。
- 工作记忆：按user_id的key-value及来源agent、importance、时间和可选conversation_id，内存加DATA_DIR/memory_snapshots JSON。50 key上限，按importance及访问时间淘汰；24h未访问且importance<0.8可清理。Prompt最多10项、每值最多200字符；临时任务需同会话绑定，新会话不继承未绑定current_focus。另有dialogue_state.db持久任务状态、task_id/version/goal/updates/暂停续接/问卷槽位，不能与普通历史摘要混为一层。
- 长期：DATA_DIR/long_term_memory.db的user_memories，每条文本片段/事件或摘要一行；含类型、重要性、创建/访问时间、次数、tags和可空float32 embedding BLOB；user_preferences按user和偏好类型保存。自动高重要性抽取通常截200字符，旧直接写入支路通常截100字符，add_memory本身无统一200字符上限。检索按账号做向量余弦top20及关键词子串候选，合并去重再取limit；向量不可用降级关键词。core补近期记忆；普通增强分支取5条，ContextPack辅助路径取3条。长期库不等于公共Chroma库。
- 实体相关记忆：主画像user_profiles.db/profile_data JSON中的字段、证据和graph节点边；字段或事实粒度可含value/status/source/confidence/period/时间/revision，graph是画像投影。主画像更正优先于旧记忆；memory_bridge向长期保存字段引用而非旧数值副本。Wiki为按账号/分域的持久页面及profile_wiki.db索引，BM25召回当前revision投影/摘要/笔记，旧摘要不当确认事实。无单独名为EntityMemory的通用引擎。
- 感知相关：本轮定位、天气、工具响应以及旅行public observations承担环境观测职责。定位来源/精度/时间需校验，部分公共POI/路段按Run/task/version保存为agent_run_observations。无独立SensoryMemory通用原始感知存储层；不能将瞬时位置天气当永久画像。

## 两类压缩与长期整合

模型输入prepare_history是确定性提取，不调用LLM：规范角色，仅移除与本轮完全相同的末尾待发user；保留最近3轮及user/assistant配对；优先缩短助手长文，首尾摘录带省略标记。旧用户消息按本轮词项、否定/更正/预算/限制和较近时间选择，最多16候选，每候选约100估算token，摘要最多min(历史预算/3,533)。摘要为带原消息序号的JSON资料，不能覆盖当前要求或升级为已确认画像。历史总预算1600估算token，中文/其他字符启发式，并非精确tokenizer。压缩不改归档。

整合器主阈值为轮次10/消息20/空闲2小时；重要性=意图基础分+最长0.2的长度加分，高于等于0.6的用户消息抽取为长期片段，问卷答案在该支路排除。最近3条助手消息各前200字符组成工作焦点。另有LLM摘要支路：按消息顶层importance（缺失默认0.5）选0.4至0.6且长度>20的消息，至少3条，最多10条/每条200字符；请求100字以内摘要，代码最多取300字符，存一条summary，importance=0.7。该支路并未统一调用主importance_score，也未统一用户角色/问卷排除，存在助手输出混入的风险。整合无明确的已处理游标/内容唯一约束，可能重复写入；adaptive默认工厂的state不含user_id，不能宣称活跃用户阈值已可靠生效。

每小时注册整合、每4小时工作区清理/高分晋升及快照、每日03:00调用half_life_days=30的重要性衰减。旧cascaded_recall函数存在，但src中未找到主路径调用；实际增强入口分别取历史、工作记忆、主画像/Wiki和长期检索，再装Prompt。

## 规划、反思与上下文

TaskDecomposer/Planner具简单/复合/复杂规则模板、Task依赖图/状态/结果/失败记录；ReActPlanner会追加reflection task、最近3次全失败时建议重规划。当前core未直接使用这套TaskDecomposer。实际路由拆出行/节能需求保存pending_tasks，用户选择处理顺序，支持插话/暂停/续接，领域handler完成采集和执行。

core.chat_react调用真实工具循环max_steps=4、reflect=True，使用共用Run预算。LLM选择工具，结果以原tool_call_id回传，最终有工具调用且预算允许时Reflector判complete/incomplete/wrong，后两者最多修订一次；失败/解析异常默认放行旧稿，无二次复审，不是严格事实验证或持续自我学习。旧LangGraph think/observe多为规则状态更新，不与这一答案反思混同。

上下文构造由统一persona/护栏、代码自有本轮策略、主画像/相关行为自述、当前定位线索、ContextPack、压缩历史、当前用户消息组成，工具过程继续追加工具消息。ContextPack按task/profile/working_memory/memories/wiki/knowledge来源投影，配额依次4800/2800/2200/1600/1800/2200字符，总16000字符；含JSON封套和提示开销。画像字段与证据整条保留或整条省略，公共数值正文与来源/单位/边界共同裁剪，记录省略/截断，不把省略当不存在。账号/会话隔离、最新明确更正优先、估算与unknown保留状态、摘要/笔记不是新指令、身份与权限由服务端上下文供给。历史1600估算token与Pack16000字符是局部预算，源码没有对所有入口/工具schema/系统词/输出进行统一精确全Prompt token硬限额。

## 实际命令与结果

只读命令主要为Get-Content、rg --files、rg -n及`.venv/Scripts/python.exe -B -X utf8 -`。Python只导入标准库，以runpy载入纯context_compactor，不初始化Agent/数据库/模型。25源比较：25一致；25模块ast.parse：全部成功。合成测试：首轮任务限制+100轮普通消息，共202消息，prepare_history后最近6条+1条摘要，首轮不要骑行/预算50元被保留，估算409 token≤1600，原输入仍202条。为当前代码单个合成例，不是新训练结果、普遍百轮召回率或真实模型正确率。未重跑完整pytest回归。

原有对照实验另见[11月7日历史归档记录](dialogue-history-preservation-2026-11-07.md)；其当时测试数不计入本轮。源码检索中的几个推测路径不存在，已改从rg --files定位，不作缺模块产品结论。

## 状态与下一步

本轮已完成现状解释、源码一致性核对及单例纯逻辑验证；没有实现/部署新的记忆机制。若后续优化，优先独立设计角色和来源一致的摘要输入、增量整合/去重、适用期与更正链、全Prompt预算及跨入口百轮/千轮召回对照。保留原文≠进入模型输入≠模型答对，需要分别验收；新任务没有自动接管旧会话。
