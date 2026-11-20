# A03/A09第五工作单元：持久化运行、步骤与同库state提交回执

本轮心跳：2026-10-31T15:55:06.573Z（北京时间23:55）。承接既有文件及CAS候选，不按旧/新命名覆盖已有证据。先设计后操作；只改工作区和隔离候选，生产数据库/服务不改。

## 目标

将实际增强聊天的RunContext落入同一个dialogue_state数据库，重建store后能核对运行、步骤状态与state revision提交，避免进程内运行记录随重启消失。仅持久化运行元数据，不保存用户原始消息、画像摘录、定位、模型/工具原始响应、异常或密钥。命令去重/结果重放、崩溃后的业务恢复和跨库Artifact提交仍为后续单元，不宣称本轮完成。

## 数据与接线合同

1. 新RunJournal在DialogueStateStore的数据库创建agent_runs/agent_run_steps/agent_state_commits三张附加表。run记录run_id、账户/会话、owner_epoch、状态、固定错误码、数字预算摘要及数据库观测时间；step主键run_id+step_index，稳定step_id=run_id:index，保留最近合法状态/类别/耗时；state commit记录revision和guarded模式。幂等CREATE不重写已有state/消息，不另迁移用户事实。
2. 增强入口在实际cid确定后立即start journal，禁止重复run_id；嵌套核心ReAct复用同一journal。单独调用core.chat_react尚无统一存储绑定，保留request_local标记，不能把本轮说成所有入口都已持久化。
3. Trace记录只投影id、白名单step/status和有限非负耗时，禁止label/detail/文本/异常/定位进入journal。绑定前已发生的memory步骤回填该最小投影，之后观察每次Trace更新。其时间为journal接收时间，不冒充提供商真实网络起止。最多1024步骤，未知类别映射other，非法字段不输出原值。
4. 在同一个SQLite transaction中写state CAS和agent_state_commits回执：run必须同owner/cid且仍running，数据库路径一致，否则拒绝并回滚state更新。legacy plain save模式也记录，但标guarded=false，不因此变成强CAS。任一步失败不得只提交state或只有成功回执；不自动重放工具。
5. activate_run结束时写done/partial/failed/cancelled/conflicted终态；对话/profile提交失败或明确模型失败的返回结果记partial而不是完整done。terminal记录只能从running更新，完成的记录不因旧回调改写。正常终态写失败必须拒绝完成结果；异常收尾若存储也失败保留原异常、标journal不可用，库中running记录留待核对，不虚报已恢复/已完成。
6. step落库故障不会吞掉用户停止或把UI回调当业务成功：标journal_incomplete，下一checkpoint拒绝新工作/提交，最终不能发布done。错误文本只使用固定公共代码，不能将底层异常内容写进run记录。
7. get/list_unfinished按账户/会话过滤并限量，供后续有权控制器恢复。检测到别的owner_epoch仍running不能自动认定其已死，不自动改interrupted或重放请求；列表注明requires_owner_verification。没有已完成产物保存/命令ID时不能承诺刷新重放相同结果。

终态补充：家庭响应增加固定plan_commit.status（saved/failed/not_requested），只有本应保存却失败才算partial，合法预览不误算失败；旅行已标记coverage.partial的结果同样记partial。该状态是本轮交付/提交完整性，不代表用户实际节能收益。

## 验收与回退

隔离测试重开store读取记录、同库CAS与回执原子成功/故障回滚、旧run/跨scope拒绝、步骤幂等更新及敏感字段白名单、真实增强正常/取消/冲突/对话保存失败终态、journal故障不发布成功、未完成运行只读列举且不误杀其他epoch；包含既有760相关合同组合。全部受控provider和临时库，不新发真实模型/地图请求。按actual-release累计白名单生成候选并记录SHA，未发布。

回退撤销新绑定/Trace observer/原子回执调用，保留新附加表及revision和新增用户消息，不删除生产run或覆盖DB。前轮CAS仍独立保护任务state。A03命令幂等/重启恢复与跨库产物提交、A09完整Observation/Decision/Artifact关联仍待实现。

发布前还需补终态记录保留/账户删除联动和有界清理；本单元不自行删除任何历史记录或指定未经讨论的保留时长。未完成这些运行维护/恢复边界前，不以本轮表和测试存在宣称整个A03已生产就绪。
