# 公共final快照引用与响应、历史及命令回放关联

日期：2026-11-02，Asia/Shanghai。承接[final快照](agent-public-plan-snapshot-loop25.md)、[版本比较](agent-public-plan-comparison-loop26.md)、[鉴权GET](agent-public-plan-http-loop27.md)及[逐项台账](../operations/agent-architecture-loop-progress-2026-10-31.md)。先设计后实现，推进A03/A09稳定产物关联，不称完整PlanArtifact或全视图统一。

## 依据与范围

loop27可按cid/Run显式冷读，但最终响应及公开历史没有指向具体公共快照的固定引用。本轮只新增小型严格引用，关联已有状态提交与同轮消息/命令产物；不复制公共payload，不改地图卡片结构、UI、模型/Jev/检索/预算/schema或真实服务。

## 提交与引用合同

- 新纯public_plan_reference模块定义schema_version=1、固定scope=public_journey_snapshot_reference_only、snapshot_id/run_id/task_id/task_version/state_revision/payload_sha256、stage=state_committed、response_delivery=unknown。ID/稳定snapshot ID、正整数版本/修订、64位小写hash严格校验，未知键/坏类型拒绝，无原文/坐标/画像/Wiki/路径。引用是locator，历史冷投影仅验证格式；实际内容/所有权/当前可读性由已有鉴权GET重新验证并与引用digest核对，不把引用当授权或签名。
- DialogueStateStore.save旧三参/默认final=False保持返回None；只有显式final_public_plan=True在原CAS/receipt/snapshot同conn内读取已插入的有限身份字段并构造引用，原conn.commit成功且StateSnapshot修订同步后才返回。故障/停止/冲突不能返回假提交引用；不修改record_public_plan既有返回值、不在提交后另开读连接、不把内存state替代已存snapshot。
- core仅使用该final保存返回的严格引用，写入本轮Enhanced响应personalization_info.public_plan_ref；清除领域adapter预置的同名保留字段，输入/导航/其他领域没有新final时不注入旧引用。没有本轮final就不根据当前task或最新历史猜引用；旧请求/旧记录不回填。
- enhanced统一保存消息前，把本轮合法引用与原presentation/command_marker同一次STM add_messages事务放入assistant metadata.public_plan_ref；核对当前Run及travel intent，不能将别的Run的引用保存为本轮产物。正文/消息、展示快照和locator共同持久化；task-state与STM仍是先后两个库，不声称跨库原子。
- live/history/命令结果各自持有独立引用副本。原“末两条正文相同即已保存”的兼容分支，在本轮有合法引用时还须核对assistant metadata.public_plan_ref相同；缺失/不同则saved=False沿原STM失败合同，不追加重复轮次、不回头补最近消息。无引用的旧分支保持。返回引用前新增有限SELECT后仍须在原conn.commit前检查停止，不能增加取消后提交窗口。

主定向兼容测试保留两个真实wrapper反例：预先同文本assistant引用的schema_version为True或1.0，Python dict相等会误报saved=True，历史严格冷投影却省略坏引用。并未证明线上生成该shape，不包装成生产事故。去重判定须先optional_reference严格规范化存储metadata再比，缺/坏仍失败；不放宽引用schema或改写历史。
- STM保存失败沿原合同：已提交公共快照不删除，无命令可partial/notice，命令则原CommandUnavailable；引用不代表消息保存或客户端交付。取消/迟到输出/Run终态合同保持。命令产物原白名单自动保存personalization_info里的引用，重放与只读命令恢复保留同值，不新模型/工具/生成/快照；不重写旧命令blob或digest。
- server.conversation_archive只在owned assistant消息上格式校验并投影可选public_plan_ref，不初始化agent、不读任务库/归档/重放，用户消息不复制该metadata。坏/未知引用省略但原正文/卡片仍可读；历史纯locator不证明底层快照仍可得，也不冒称浏览器已收到原回复。

## 验证及回退

冻结core.py/demand.py/conversation_archive.py与SHA；修前正常城市响应和同轮owned历史缺引用两个反例留档。覆盖同事务序列化身份/hash、commit故障/停止/第二final冲突不返回引用、默认返回兼容、正常/partial/确认/修订/导航/旧adapter、真实命令重放/冷恢复、单日改前后旧历史稳定、消息失败跨库边界、坏引用/foreign/无DDL冷读及JSON/SSE/jobs标准序列化。合成账号/数据库/temp、受控provider，本地HTTP/子进程走正常审批，0新真实模型/地图请求，旧4次不复用。相关/actual-release限定候选/foundation/独立窄审/SHA/diff/失败归档，不把pytest当用户收益。

不部署/生产迁移/重启，不动greenagent.top/data-prod/8001/命名隧道/网络/受管机制，不整包覆盖其他dirty。回退恢复三冻结来源并停用新引用模块，保留快照与既有消息，旧历史忽略可选字段即可，不删除业务记录。结束前写operations、PROJECT_MEMORY及台账。完整产物/profile/wiki/Decision/各视图/交付、有界继续/有效期/保留删除/跨库、其他领域/完整门禁/限定发布、先审/实测仍待，11项未完成、心跳ACTIVE。
