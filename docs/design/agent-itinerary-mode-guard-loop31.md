# 城市公共相邻路段的明确交通方式守卫

2026-11-02，Asia/Shanghai。依据[11项审查A04/A05](agent-architecture-revision-audit-2026-10-31.md)、[持续合同](agent-architecture-loop-2026-10-31.md)、[台账](../operations/agent-architecture-loop-progress-2026-10-31.md)及loop30已归档旅行只读前置。设计先于行为改动。推进A05首个有限切片，不是全天步行/天气/预约/门到门可行性。

## 事实、目标与范围

TravelPlanningTool正常实现已按mode筛选，点到点RouteHandler也复核返回type；不能声称真实提供商已经违反“只坐公交”。但城市journey._route仅验证几何/距离/时长，受控异常工具返回步行和公交时可能按原较短时长推荐步行。缓存复用与loop29继续若保留不合mode的旧verified道路，也会绕开新查询守卫。此轮在共同Run/结构化计划/模式输入已有前置上，补齐结果与复用的执行验收。

只使用原request/route_preferences.mode，复用RouteHandler现有transit/cycling/walking/driving→type分类；all为default_or_unrestricted，不能因旧sources标provided就称用户明确要求全部方式。通勤习惯、家庭舒适、Wiki和推测不升级为旅游方式限制，不新增画像字段、模型/阈值/评分/排序或provider请求。现有max_walking_minutes字段缺每段/全天等统一语义，公交步行未知也不能当0，本轮不自行规定。

## 最小实现

- 新纯travel.mode_constraint定义原模式分类单一来源与normalize_mode/filter_routes/routes_match_mode。RouteHandler导入同一分类，其原整批观测拒绝规则不改。坏/未知mode拒绝，不静默变all。
- journey._route在原_valid_route几何/数值验证之后，先按mode保留合法候选，再对保留集执行原推荐逻辑。保原顺序、路线数值/几何/碳边界，不重排/重算。all的合法既有行为保持；全部不匹配时unavailable/MODE_ROUTE_UNAVAILABLE，不回退另一方式，不新查询。容量沿现公共leg最多8条，异常超范围拒绝，不静默截断。
- 每个新查询leg带有界mode_filter说明：schema/scope/实际requested_mode、可核验几何候选中的原位置、保留位置及排除的固定type（未知自由文字用unsupported），不复制原provider文字、坐标/查询或用户画像。记录只对应此结果筛选，不是新的采集/全旅程可行性证明。原on_evidence/public_leg/public snapshot codec不扩；合法公共路线值/hash语义保持。
- build_journey只有旧verified路全部符合当前mode才整日复用；不合则不沿用，走原有界新执行。有效缓存保原点/日/道路/时间，且不伪造新on_evidence。默认all保持原兼容。
- road_continuation._prepared要求原verified道路也符合冻结route_preferences.mode；不合或坏mode先拒绝，不修改旧快照或重写旧证据。新缺路自然通过共同_route守卫，旧合法verified仍不重查/不发新采集。
- ItineraryHandler响应增加小型mode_execution说明，绑定实际task id/version（可用时）及执行mode。非all只称当前任务保存的方式，不凭commute/comfort/Wiki推断来源；all称默认/不限。明确作用范围仅公共相邻路段，未知或不匹配不自动换方式。正常、确认、日改及补路统一使用；不把缓存或旧mode_filter称新provider查询。原卡schema、TodayCard、历史白名单及公共快照codec均不改；正文及原command携新解释，冷历史结构化模式记录仍留后续A09。

## 验证、证据、发布与回退

冻结journey/handler/road_continuation/route_handler并核对loop30 SHA。先留受控坏工具（公交约束却回步行5分钟/公交20分钟）的修前反例；另验证不合mode旧缓存/继续先拒。覆盖四模式/all、无合法结果、原排序/几何不变、未知/超容量、正常提供器不额外调用，模式更新/否定/引用/第三方/默认all、候选确认、日改、partial补路、新旧证据时间及命令/JSON/SSE/jobs/取消预算/公共hash兼容。只隔离合成DB/账号/受控工具，无真实服务或旧4次额度复用，不把异常工具案例称生产事故。

相关、actual-release限定累计候选/foundation、独立窄审、SHA/AST/失败与局限归档，root唯一完整套；结束写operations/PROJECT_MEMORY/逐项台账。测试数量不替代自然人收益或独立质量门禁。

本轮不部署/迁移生产/重启，不改greenagent.top/data-prod/8001/命名隧道/网络/模型/检索/Jev/排序配置，不带其他dirty碳因子/政策。回退限4既有来源+新模式模块，保既有Run/快照/消息/命令，不删除释放重试。A04完整来源/token、A05步行/天气/开放预约/全程、A06重叠、完整产物/历史/保留/跨库/其他领域/门禁/限定发布与旧异常延迟/真实服务/自然人实测仍待，11项未完成，心跳ACTIVE。

## 实施核对：采集与结果限制分开（同日）

正式26例首轮在修复测试导入路径后有21通过、5失败：5例误把mode参数理解为“底层只采集该方式”。只读核实既有TravelPlanningTool._gaode_route始终有界采集公交、骑行、自驾、步行，再在execute按mode筛结果；本轮不改其采集/预算机制。验收改为同一原有4类采集序列不增查询，城市接纳和推荐只使用符合mode的结果。文案仅称筛选，不称仅查询公交；不将此旧采集行为包装为新故障或暗改transport调用。26项另有一轮因测试fixture误导入cache而全部setup error，修正为agent.cache，仅测试夹具。
