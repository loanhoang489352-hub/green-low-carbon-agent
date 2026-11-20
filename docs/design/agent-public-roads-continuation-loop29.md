# 当前公共行程未核验路段的显式有界继续

日期：2026-11-02，Asia/Shanghai。依据[loop28引用](agent-public-plan-reference-loop28.md)、[11项审查](agent-architecture-revision-audit-2026-10-31.md)、[台账](../operations/agent-architecture-loop-progress-2026-10-31.md)。设计先于行为改动。本轮推进A03一个可独立验收的继续切片，不是通用重启恢复或全旅程可行性。

## 前置事实与收窄

现journey只整日复用；partial日重查全部点/路，reuse_partial_days则会连缺项跳过，不能当继续。generic continue会合并文本并增加task.version。公共codec与原MAX_LEGS均限制4段，不能为继续静默扩容。因此仅支持：当前active owned travel、完整structured proposal、所有公共点均已核验（非待确认预览）、无未计划日/未解析点、总点≤原8点且原相邻需求≤4段、至少一段未verified。缺点/候选未确认/旧或mixed格式/容量超限另留后续，不自动改proposal或参数。

## 显式命令与绑定

- 增加plan_action.type=travel_roads_continue，严格仅type/reference；reference沿loop28完整严格locator。使用固定消息“补查当前行程未核验的公共路段”，要求conversation_id、无实时location，不能靠普通文字“继续”启动，也不把自由新约束文字吞作继续。JSON/SSE/jobs共用原严格action校验、认证、命令ID/请求hash及账号key门禁，不改变权限或新增执行端口/UI。
- 进入新Run，用当前owned任务状态/版本验证；同mode=ro/query_only事务读取当前state与原Run/快照，验证原reference全部身份/hash/receipt/采集链接，原Run必须终态。拒绝未知/foreign/损坏/旧task/version、当前公共投影与原快照不同，或同task/version已有更晚final。不能仅以task_version相等判断最新。核心输入读到的state revision过期也拒绝，最终仍用原CAS防并发提交。
- 专门itinerary_road_continuation规则作为控制动作，保留task_id/version、goal/updates/结构化proposal/已确认点/路线偏好，不经generic task编辑合并；只增加新Run与正常state revision/消息。action只携引用，不接受客户端POI/坐标/道路/预算。来源读取或核验失败不请求新工具，不换旧命令token/自动重放。

## 领域执行与证据

- handler.prepare重新从固定任务库核验来源，propose直接render已存proposal、generation为reuse并明确补路说明；不调用模型，不触发unmatched自动revise或改变点顺序/交通偏好。无可信继续服务适配器则拒绝，不回退模型重新规划。
- 新继续函数使用原_Budget/_route/RunContext/provider_runtime；保留原45秒/HTTP额度、MAX_PLACES/MAX_LEGS和REUSE_SECONDS窗口，不新增模型/阈值/排序。父预算/取消/迟到结果、容量与幂等合同保持；这是显式新Run的新预算，不修改或重置旧Run预算。
- 按structured原日序/位置槽核对day_signature、requested_name/place_index/城市、已核验公共点及原时间；沿既有REUSE_SECONDS判定，拒绝负年龄/过期，不能刷新缓存时间。只复制通过原公共codec校验的点与verified原相邻道路；重复非相邻ID不合并，邻接同ID无可补路段时拒绝，不拼A→B+B→C成A→C。
- 原点时间、day observed_at、旧verified道路几何/度量保留；仅缺/未verified原相邻段调用_route。旧证据不发on_evidence、不伪装本轮provider_query；本轮只记录实际新完成道路，not_loaded/预算停止不包装成完成证据。新snapshot current_run refs仅新道路，旧来源通过continuation base_ref的明确执行元数据说明，不扩旧观测codec。
- 完整/partial覆盖按原相邻需求与新实际结果计算，仍可能失败/partial，不承诺更优/开放预约/全旅程可行性或交付。最终走原validate/finalize、guarded CAS/receipt/new snapshot/ref、STM及command产物；旧快照/消息/命令保持不可变。回放同command_id不再请求模型/工具；旧base_ref在新final后不再继续，需当前新ref。

## 验证、发布和回退

实现期静审补充（测试前）：公共点可能保留提供商“杭州市”而日程城市为“杭州”，同城检查沿用原journey._city去市后缀合同，不改原地点文本或证据时间；不得用精确字符串误拒正常既有证据。

相关回归补充：319项首轮318通过，旧loop25真实子进程用stdin.readline作提交后的暂停屏障，父terminate后紧接communicate会关闭stdin；该次读取到done而非running。原码单例与冻结loop28候选单例各1通过，单次失败的确切调度尚未捕获，不冒称生产缺陷。独立审阅确认EOF可释放该旧屏障；先冻结旧测试，仅将等待改为threading.Event().wait()，消除stdin关闭这个正常完成出口，保留真实子进程/OS终止及原running→interrupted、hash/unknown全部断言。产品Run/receipt/codec及终态语义不改；保留失败XML和前后测试来源，不以重复运行代替此夹具修正。

先冻结core/handler/task_context/chat来源与SHA，保存缺专用core/HTTP继续的修前反例；受控两点缺路/三点部分路验证不再检索点、不重复生成、保原点/日/旧道路、只补缺路、同task.version新Run/ref。覆盖旧/foreign/同版本更晚snapshot、过期/候选/缺点/legacy/容量、严格action/固定message/location、所有权/原始时间/无假采集、取消/预算/CAS/重复命令、JSON/SSE/jobs及历史引用。合成DB/账号/temp与受控provider，0新真实服务/旧4次复用。相关、actual-release限定累计候选、foundation、独立窄审与SHA/diff/失败证据归档；pytest不代表自然人收益。

本轮不部署/生产迁移/重启，不改greenagent.top/data-prod/8001/命名隧道/网络/受管机制，不整包覆盖其他dirty。回退恢复限定来源并停用新增继续模块/类型，保留既有Run/快照/消息，不删记录释放重试。结束前operations/PROJECT_MEMORY/逐项台账区分实现/验证/部署。完整继续/保留/删除/跨库、完整产物/统一视图、其他领域/门禁/限定发布及先审/质量实测仍待，11项未完成，心跳ACTIVE。
