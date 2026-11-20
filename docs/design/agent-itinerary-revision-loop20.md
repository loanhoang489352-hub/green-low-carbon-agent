# 第二十轮：观测后有限剔除未匹配的自动日程候选

2026-11-01，承接loop19/A01/A02。先读长期记忆/loop/架构审查/台账及actual-release，仍20261013-002655-93aa2b。只本地实现/合成验收，无生产迁移/发布/重启/资料外发，不追加真实provider/旧4次额度；greenagent.top/data-prod/8001/隧道/网络与重启限制保持。

## 依据与独立范围

城市候选已结构化且由地图观测，但runner只执行五阶段，revise未接；工具明确未匹配的自动建议仍在最终正文/候选JSON中。此轮接一个确定性、最多一遍的观测后修订，不新增模型调用、地图请求、排序/阈值/模型参数或Jev决策，不自动生成替代地点。仅剔除可安全识别的assistant候选，再从同一轮已有观测投影当前版本，新的相邻段缺证据就仍缺失。

## 合同

- 共同runner仅在partial且handler显式revision_requested为真时调用一次revise；返回严格DomainRevision(work, applied)。applied后再execute/validate一次，不循环到成功；其他handler/无资格请求仍原五阶段与not_requested。最终验证才决定本单元partial，不升级其他来源已标partial的Run。记录实际阶段与applied/passes，取消/预算/异常边界保持同Run，不新建预算。
- 新travel.revision纯规则helper只接受当前owned active task、同task_id/version的完整structured proposal和新观测。无当前Run、legacy/mixed/坏proposal、selection_only、个人Wiki上下文、预算受限/缺provider/未知/歧义/待候选确认均不触发。只处理本轮有unmatched观测、无备选候选的日序，修改时只在用户本轮受影响日序内。
- 保留用户原消息/任务goal/updates中可归一对应的名称、day_constraints明确地点、confirmed_places；有这些约束或确认/待确认记录的日序保守保留。至少留下一个已有verified公共地点，不删除整天/改城市/天数/剩余地点顺序。状态为unmatched仅表示本轮未取得匹配，不宣称地点不存在。
- 修订在副本中移除候选，并清理仅关联该候选的assistant assumptions；parse_proposal再严格校验，更新对应day_suggestions与最终正文，未改天数据保留。仅同任务当前观测可投影；复用点的坐标/来源/时间不变，仅调整当前position。确认记录不重定位。
- 重投影只保留新顺序中仍为相邻、原本已有的同端点路段，绝不把A→B、B→C拼成A→C，不补直线/坐标/碳量。新相邻段无现有路段则仍partial/verified_routes缺失；覆盖分母随合法候选变更，正文明确移除数与仅复用观测，不将分母缩小包装成验证收益。
- 抽出journey输入signature的纯函数，算法/缓存时间窗保持，与重投影共用，避免新旧输入错配。重投影过滤/重定位当前observations，旧进度仍按时间先后保留，不从旧观测伪造本轮provider事件。
- handler第二次execute为已有观测投影，不扣第二次tool/model或重置45秒/24HTTP子预算，不发任何新I/O。revise前重读owned task身份/版本/active_domain，不一致StateConflict；core最终仍由既有CAS与命令回执提交。先前其他副作用不回滚，最终当前方案/地图/历史/重放使用同一修订结果。

## 验证

实现澄清：`prepare_wiki_context`关闭时也返回带enabled/context/sources/revision/fingerprint的非空状态对象。仅明确disabled、无context/sources且无error的空状态可视为无Wiki材料；enabled、内容/来源、异常或未知对象均保守拒绝修订。保留首批两项因状态对象误判仍失败的结果，不把关闭Wiki改为开启或删资料。

依赖补充：全局assumptions在旧day_suggestions中附着于末日，可能引用另一天被移除的自动候选。除地点变更日外，凡保存的建议正文仍引用被移除名称，也从同一修订proposal重投影该日展示；不改该日地点、签名、观测、道路。无此引用的未受影响建议逐字保留，防止后续编辑复用旧展示时重新出现被移除名称。

冻结3既有源码/SHA；先保存正常隔离增强入口中未匹配自动候选留在正文/JSON的真实反例。合成公共provider、正常schema/构造/账号，覆盖中间/末尾剔除、无新路段/请求、未改天/几何/时间保留、用户/确认/Wiki/歧义/预算/坏结构拒绝、最多一遍、同Run配额/取消/版本冲突、字段及正文/历史/命令一致。所有原五阶段合同对不修订任务保持，实际release39白名单加新helper，相关/累计回归及8类39基础合同、SHA/diff/失败/修正归档。

## 回退与边界

仅恢复3本轮冻结源码/移除新helper接线，不覆盖其他dirty、不删Run/用户数据；无schema。不是通用LLM规划或可行性替代搜索；所有被保守拒绝的情况继续partial/候选确认。模型驱动修订/新路线查询、画像约束、完整可行性/家庭端用途、跨库恢复/保留、完整发布门禁、独立质量/真实provider/RAG/可选引擎、旧异常延迟、20题先审/自然人实测仍待。foundation通过不放行release；后续发布仍须受管候选/SHA/备份/回退。
