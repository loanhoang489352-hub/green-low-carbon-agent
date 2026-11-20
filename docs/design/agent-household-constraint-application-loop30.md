# 家庭候选约束的实际应用记录

2026-11-02，Asia/Shanghai。依据[11项审查A04](agent-architecture-revision-audit-2026-10-31.md)、[持续合同](agent-architecture-loop-2026-10-31.md)、[进度](../operations/agent-architecture-loop-progress-2026-10-31.md)及loop29。先行只读调查见.dev-run/architecture-loop30/profile-preflight与profile-preflight-energy。前置调查受平台用量限制中断，提示本地16:16后重试；08:17:43 UTC正常恢复，无换模型/绕限。此前未改产品。

## 目标、依据与边界

共同Run/领域阶段、结构化日程、幂等/取消与基础门禁已有可验证前置。现在推进A04首个家庭切片：把原EnergyPlanner真实执行的候选排除变成可核对的ConstraintApplication，并说明本轮偏好来源及冲突；不把prompt中出现的资料称为已应用。现planner筛选/估算/排序与家庭handler、plan_json存储可以复用，无新DDL。

只覆盖家庭候选硬筛选及priority来源。原全部规则和顺序保持：去重模板候选→already_doing|excluded_actions组合排除、gas/滴漏/白炽灯/既有26℃条件→非明确电热水器排除→原[:12]→comfort排除→原造action/估算/排序/Jev/模型复查。组合排除不虚构already_doing比excluded_actions优先；分别记录命中标志，统一reason。不能把comfort前截断移后补位。不改价格/因子/模型/阈值/排序/预算或Jev开关。工作区dirty policies不进候选。

## 数据合同和接线

- 新纯模块agent.energy.constraint_application：evaluate_candidates(ids, profile)返回原顺序kept IDs及规则记录；每个已提出模板候选仅一个kept/excluded/not_considered结果、固定reason和字段，不记录未提出候选为已排除。记录schema_version=1、scope=household_candidate_constraints_only、rule_set=existing_household_rules_v1、stage=rules_evaluated；blocked为not_evaluated、固定guard码、无候选或排除断言。
- 有界白名单记录candidate_ids/kept_ids、每项action_id/outcome/reason、原筛选必要输入（priority枚举，已做/排除的已知行动ID，gas/滴漏/白炽灯布尔或未知，原温度是否达到既有26阈值、电热水器是否明确登记）；不复制画像原文、设备自由文字、账单、地址、账户/cid、Wiki、模型推理或密钥。不把kept称作最终推荐/最优或实测；最终排序不是此记录的作用。
- bind_application补plan_id及可用run_id/task_id/task_version，source_context只接实际prepare读到的main_profile和实际overlay顺序。本轮明确priority > 本会话合法priority_overlay > temporary_overlay > resolve_profile现值；保原行为。匹配主画像_evidence的严格值/类型、chat_explicit/user_form及confirmed/estimated才相应标记；旧值、默认、缺证据保持unconfirmed/unknown。记录被本轮覆盖的画像priority枚举及状态，不泄露原始文字。profile_updated_at仅实际读到且合法的时间，无revision则不编造；propose随后新写回的版本不能冒充prepare读取版本。
- Wiki和推测明确not_used_by_rules，不能自动成为家庭硬约束；本单元不新增长期事实写入。其他输入只说明来自resolved字段，不能因规则消费称它们全部已确认。临时preview overlay并不必然是当前明确自述，来源标temporary_overlay。
- 上述not_used_by_rules的范围仅是纯规则器未直接读取独立Wiki/推测上下文。旧resolve_profile若已提供未确认/旧来源priority，原规则仍可能按该值筛选；本轮保行为并如实标resolved_profile/unconfirmed，不宣称已取消所有上游推断影响。是否收紧这类旧值是后续独立行为设计，不能把本轮来源记录包装成所有画像来源已治理。
- EnergyPlan尾部可选constraint_application默认None；to_dict新记录严格验证并复制，旧无字段保持旧投影。household_store原plan_json写入自然包含记录，load_plan须严格读回可选字段；坏可选记录省略且保旧正文/行动，不升级无依据来源。不回填旧plan。旧EnergyPlanner列式save_plan/load_plan没有此新记录持久化合同，仍legacy无记录，不伪称全路径已统一。
- 存储静审补充：原save_plan_variant在to_dict前可先UPDATE旧active状态，新严格metadata序列化可能因此留下未提交更新。先用隔离库验证；本轮限定将完整JSON序列化/校验移至取写连接和任何UPDATE之前，坏新记录返回原False而不开始修改旧active，不扩大为重写全部旧事务。正常SQL及状态规则保持，原/修后证据保留。
- 元数据绑定补充：live to_dict要求record.plan_id与当前EnergyPlan.id相同；load的可选record同时匹配JSON外层id及查询plan_id才投影，否则仅省略可选记录、保原plan/行动。原guard实际还含GUARD_MISSING_INFO（人数缺失），not_evaluated必须兼容它而不新增守卫。排除摘要按固定原因列出真实模板标题，候选容量未考虑项单独说明，不归因于舒适；未被原规则访问的坏温度字段不能因新审计无条件float而引入异常。
- EnergyHandler.prepare保存安全source_context及当前任务身份；propose在实际generate_plan后绑定记录并冻结。validate除原action守卫外还核对记录不被模型/adapter改写；blocked metadata为not_evaluated，不新增方案/报告写入。finalize把同源记录放plan_dict/personalization，追加固定可读的排除说明，原卡schema/TodayCard不变。原household保存、命令hash/重放、JSON/SSE/jobs自然携带记录。历史正文保排除说明；冷历史不新增任意personalization投影，结构化历史关联留后续A09。

## 验证、发布与回退

冻结planner/models/household_store/handler来源并核对actual-release或loop29 SHA。修前正常planner缺记录与正常增强输出缺来源/排除解释反例；正式测试舒适单字段对照、组合排除标志/设备/未知/26原边界、[:12]先于comfort、blocked无评估、显式/task/确认/estimated/legacy/preview冲突、Wiki有无不改规则、JSON持久化与load/旧坏记录、模型篡改/取消/preview不写/命令回放及三个入口。用冻结旧筛选函数/真实旧planner对照保全部行动值和顺序，不能为通过改旧断言。只隔离合成账号/DB/受控provider，0真实服务或旧4次额度复用。

相关回归、独立窄审及实际release限定累计候选/foundation验证；保存失败、修正、SHA、来源、方法和局限。root唯一完整套，协作窄任务不重叠全套。结束更新operations/PROJECT_MEMORY/逐项台账区分设计/实现/验证/部署。

本轮不发布/生产迁移/重启，不改greenagent.top/data-prod/8001/命名隧道/网络，保护其他dirty。回退限定上述4既有来源和新模块，旧plan/消息/命令保留不删除；记录不能当额外执行授权。A04旅行约束、所有事实逐字段版本来源/对照收益与token预算、A06端用途/重叠、A09完整版本产物、其他领域/完整门禁/限定发布与自然人实测仍待。11项未完成，心跳ACTIVE。
