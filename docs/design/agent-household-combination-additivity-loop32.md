# 家庭措施组合可加性与未分摊基线

2026-11-02，Asia/Shanghai。依据[11项A06](agent-architecture-revision-audit-2026-10-31.md)、[持续合同](agent-architecture-loop-2026-10-31.md)及[台账](../operations/agent-architecture-loop-progress-2026-10-31.md)。先文档后行为。承接loop31，实施A06首个有限切片；不将其称已完成真实端用途基线或交互系数模型。

## 现状与选择

现有19个模板只描述设备/category/单行动参考/scales_with；没有baseline_id、端用途用量分摊或联合效果公式。planner.total_*、variants.summarize_actions、HTML报告分类行、独立energy API和旧门户存在分别求和，门户还会把null总量reduce回填。原说明已提示“可能重叠”，但它不等于验证过组合可加。weekly把全plan.to_dict拷贝后换成选择子集，新摘要也须重算该子集。

只读前置保存在本轮preflight-energy及preflight-consumers。实际release/loop31限定候选的policies.py与workspace已有dirty不同（模板旧费用/碳列），本轮不纳入、不改该文件；exact 19 ID/设备/category映射相同。后续限定候选从实际release构建。

本轮采用保守状态，不发明节能率、独立性、分配份额、交互系数或新排序：**单行动仍可展示原有合规年度参考；两个及以上行动没有已分摊共同基线/联合模型时，组合年度金额、碳、电、水合计为None，不能机械加总为组合收益。**原独立行动参考和可以保留为明确命名的兼容/核对值，不作为新界面组合数值或净收益。任何组合均不新增实测/经核证收益。

## 接口与实现

- 新纯`energy/combination.py`提供`assess_combination(actions)`，只读行动字典，不读DB/画像/Wiki/模型/配置或外部服务。复用原variants.quantified_fields年度/类型/非负有限数口径，四指标各自保留reference_sum、quantified/unknown count、combined_value与status。空/无已量化指标为unquantified/None，单行动合规值为single_action_reference；多行动为joint_baseline_unallocated/None，即便只一条能量化，也不能把其余未知当0或整个组合已核算。原真0不丢。
- 以exact已有模板ID给出potential shared scope，不按自由ID/标题前缀推测：空调双措施、热水器/淋浴、燃气灶、淋浴流量/时长等共享设备或用量边界；待机按已有动作语义和设备数缩放标未分摊范围，不能冒称某台设备用量。只报告安全固定scope/原因码和原1-based位置，不报告私密画像或自由ID/来源文本。重复ID保原位置并标共享；未知ID保原位置/计数，不能丢掉后声称剩余组合完整。记录声明baseline_status=not_allocated、joint_model_status=not_calibrated、verified_savings=None；不是端用途实测分布。
- `variants.summarize_actions`沿原量化口径计算并保留旧raw reference和counts，原annual_saving_cny/co2字段改为安全combined_value，新`combination_assessment`携实际状态及说明。build_variant_plans候选、筛选、权重、排序和前三不变，各变体只汇总各自行动。模型/Jev接口/参数不改。
- `EnergyPlan.to_dict`保原legacy total_*数值、列式schema/存取、单行动值及顺序；将其明确标为legacy independent action reference sum，saving_summary/variant summary由实际actions重新派生。新派生记录随原plan_json保存；旧load不信任旧summary，重算实际行动，不增加DDL或伪补旧profile/wiki版本。
- HTMLReporter对实际full/各variant action重新求新summary，不信任旧传入的已求和summary；header/variant金额及分类图以新combined_value为准，None显示“暂不合计”，不回退raw和。多行动未分摊时不画可加金额条；单行动原金额和真0保留。原单行动描述/公式/因子不改。
- 独立`server.energy._build_plan_variants`附同summary，保原legacy totals及原picks；web/energy所有normal/echo/level2显示读新summary，未知或缺summary均不从legacy totals/reduce复活合计。保单行动卡、选择/保存/鉴权、现有HTML转义。历史聊天卡schema不扩；原TodayCard本无展示合计，不造新schema。
- `WeeklyEnergy.start`在原snapshot替换actions后只重算新saving_summary，保证与选择的1–3件相同；原自报/verified_savings=None、幂等与历史逻辑不改。chat_summary补一条基于实际plan全行动的新组合状态说明，正文/原command/JSON/SSE/jobs按原保存，不声称显示前三是全plan合计。

## 验证、发布、回退

冻结8既有来源：variants/models/html_reporter/报告模板/server energy/web energy/weekly/response；新module另列。先记录旧双措施摘要相加及门户null回填的修前反例。验证单项真0/未知/非年度/非有限、2条同设备/淋浴与热水/待机/未知ID/重复位置、多行动仅一量化、全量与变体/周子集差异、原候选数值/顺序/legacy total不变、plan JSON重开派生、原command重放、报告与门户unknown不fallback、三HTTP入口。受控合成DB/账号，无真实外部请求或旧4次复用。

相关后以实际release构建累计限定候选，由root唯一完整套及foundation，独立窄审绑定SHA/模块路径；保首次失败和仅测试误假设的修正。无生产迁移/部署/重启，不改greenagent.top/data-prod/8001/隧道/网络/模型/检索/Jev/排序或dirty政策因子。回退仅8来源+新module与专项测试，保原持久化动作/Run/用户消息，旧读取忽略派生额外字段，不删除数据。

本轮完成组合可加性状态与各新消费点的诚实空值，不完成设备用量分摊、季节/人数/电价联合模型、真实测量、采购成本净额、完整A06或11项。新联合公式/参数/阈值若需用户审阅，先列具体表再启用；不将缺少自然人材料包装成收益。结束更新operations/PROJECT_MEMORY/逐项台账，心跳保持ACTIVE。

## 独立反例后的门户兼容补强（实施前追加）

独立Node在首个限定候选发现跨版本边界：旧saving_summary有annual_saving_cny=30但没有新combination_assessment，或外层annual=30与内层combined_value=None矛盾，原首版门户仍显示组合金额30。当前新API会重算安全，不据此声称真实API普遍错算。修前脚本与来源/输出留在独立证据。

本轮门户应仅在实际actions恰为1项、新assessment schema/action_count及metric single_action_reference/计数一致、外层annual值=内层combined_value=实际单行动原指标且为有限非负数时显示单项参考；多项、旧/缺/矛盾摘要均暂不合计。normal/echo/level2共用此守卫。它是展示输入一致性检查，不是客户端证明估算来源或绕过服务器权限。保持单项真0，旧summary不猜已通过新组合核验。根正式用例和消费者窄测增加修前/修后验证；首个已运行完整候选按其旧SHA留档，产品变更后再构建新限定候选验收，不以旧pass代替新来源。

同次首候选1971例中1965通过/2失败/4跳过：chat_summary替换原警示后漏掉既有“尚未实测/保证收益”可读提示，旧两例指出兼容回归。补强先保留原年度估算、未实测、非保证收益提示，再按新摘要真实action_count追加多行动暂不合计；不改测试放过，也不退回机械相加。
