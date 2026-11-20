# 两个final公共行程快照的只读版本比较

日期：2026-11-02，Asia/Shanghai。承接[loop25](agent-public-plan-snapshot-loop25.md)与[11项台账](../operations/agent-architecture-loop-progress-2026-10-31.md)，本轮推进A03/A09可独立验证的公共版本比较；不是完整PlanArtifact、恢复或质量评分。设计先于行为改动。

## 依据与范围

loop24仅比较本轮采集，缓存/确认可能没有新观测、修订会改变位置，不能据此判断最终公共内容。loop25已在最终guarded CAS与receipt同事务保存不可变公共快照。本轮比较两个明确Run的这些快照，沿用真实release限定候选；不修改生成/检索/Jev/预算、schema、UI或HTTP路由，不读生产数据或调用外部服务。其余dirty保持。

## 合同

- 新RunJournal.compare_public_plans(user_id,cid,left_run_id,right_run_id)。运行ID沿用严格格式。单mode=ro/query_only读事务先检查两侧完整owned Run范围；任一未知/foreign统一None，不暴露哪侧存在，也不解码另一侧载荷。
- 同一个SQLite读快照中验证两侧final快照。抽出loop25现有conn内读取函数，原public_plan行为保持。复用原大小SQL屏蔽、规范JSON/绑定hash/guarded receipt/采集原hash/精确item关联检查，不另开每侧连接，不初始化agent/store/DDL/中断归档。
- 已owned但无final快照（包括导航、旧schema）明确not_committed；comparison_status=missing_final_snapshot，内容不可比较、不把缺失称删除。不同task为different_tasks，只返有界版本摘要，不排列无关公共内容。同task才返回same_task与确定性公共内容差异；task_version相等不假定产物相等，不推断左右先后，反向比较保持用户指定顺序。
- 摘要保留run/snapshot/task/version/state_revision/hash、原run_status、state_committed与response_delivery=unknown。失败/取消/中断Run已有提交仍可比，done不证明交付。没有快照不填造task/version/revision。
- public_projection_equal精确比较规范公共字段（包括原来源、原时间、数值表示、几何、覆盖、未知字段），排除acquisition_ids与acquisitions_for_task_version等本轮引用身份。引用单列为left/right acquisition references及固定literal_reference_equality，不把新Run ID当地点或路线改变，也不把相同公共值当新鲜查询。
- 按day与position对齐places/legs，明确alignment=day_and_position_not_poi_identity。每槽显示both_public_entries/only_left_public_entry/only_right_public_entry、两侧原公共值和采集ID、public_equal；只表示公共投影存在差异，不声称真实地点删除/移动/替代、更优或已执行。重排在相关槽展示两个原值，不靠名字猜跨位置身份。日元数据保留day_observed_at/unresolved/未加载数量，非位置明确的未解析项原列表整体比较，不任意配对。
- 顶层duration/proposal_format/availability/coverage/missing_fields逐字段精确比较，完整/部分/无公共证据保持原词，不推断部分未列内容不存在。返回有序全部相关日/槽，不截断路线或差异。单侧原上限1MiB/90日/8点/4段与32条引用保持，输出内容不重复附整份payload，比较输出编码总大小上限6MiB，拒绝超限而非截断。
- 内部错误沿用固定RunJournalUnavailable，不泄SQL/路径/原文。输出深拷贝，修改比较结果不影响另一侧或存储。

## 验证与回退

先冻结run_journal.py/public_plan.py与SHA，实际正常日改和相同公共值不同采集Run的缺端口失败留档。覆盖原生成/缓存确认/修订/导航缺final、同版本不同Run、反向/自比/不同task/foreign与legacy、单事务并发可见性、query_only无DDL、原来源时间/几何、int与float规范文本差异、所有完整性故障与SQL超载荷。受控合成数据库/模型/工具与真实隔离子进程读取，不新增真实服务请求。相关测试及actual-release限定累计候选、8类39foundation、独立窄审与SHA/diff/失败归档。pytest数不代表自然人收益。

本轮不部署/迁移/重启，greenagent.top/data-prod/8001/命名隧道/网络及受管限制保持。回退恢复两冻结来源并撤离新增比较模块接线，保留历史快照和观测，不删除业务数据。结束前写operations并更新PROJECT_MEMORY与逐项台账；完整产物/交付/恢复/有效期/保留、其他领域/门禁/限定发布及先审/实测仍待，11项未完成、心跳ACTIVE。
