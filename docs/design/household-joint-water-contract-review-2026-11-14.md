# A06下一切片：同一端用途流量与时长联合模型的输入合同

2026-11-14（Asia/Shanghai）。只读审查与待实施设计，交由主会话决定实施阶段；没有修改src、测试、配置、生产数据、共享PROJECT_MEMORY或总台账。没有模型/地图调用，没有自然人效果数据。

## 现状及最小可实施边界

依据已读PROJECT_MEMORY、架构loop合同、2026-10-31审查第6项和进度台账A06，以及下列源码：

- `src/agent/energy/combination.py::assess_combination`：用模板ID提示可能的空调、热水、淋浴、燃气范围；多行动的四项combined_value全部None，reference_sum独立保留。没有设备实例、共同基线ID、共同观测窗口或作用后的状态。
- `src/agent/energy/models.py::HouseholdProfile`：有shower_minutes、shower_flow_lpm、showers_per_person_week、family_size、water_price_per_m3及confirmed_fields；没有更换花洒后的目标流量或共同端用途版本。EnergyAction有estimate_details，但无明确baseline_id/effect_id。
- `src/agent/energy/estimation.py::shower_scenario`与`planner.py::_estimate_shower`：只有缩短淋浴的单项情景，用缺省流量/频率区间、全年52周及热水温升/效率假设，已经标情景；不能把这些值搬到新合同中当真实家庭共同基线。
- `src/agent/energy/variants.py::summarize_actions`：只传actions给assess_combination，不传profile或共同基线；新增联合结果不能直接通过旧独立参考值反推。

当前防止机械相加的降级是正确的。但“全部未知”尚不构成端用途联合计算。最小下一切片可选择**同一淋浴端用途的流量改变与时长改变**，因为它能以明确输入进行单位守恒计算，无须学习新节能率、选模型、设排序阈值或伪造住户数据。先建纯计算与合同，旁路输出；不直接改线上行动选择和原schema1。

## 建议纯接口

`evaluate_shower_joint_effect(baseline, intervention, bindings) -> JointEffectResult`

输入必须由调用方显式提供；该函数不读数据库、不加载模型、不查价格、不填默认值、不修改输入。

| 对象 | 必需字段及规则 |
|---|---|
| EndUseBaseline | schema_version、baseline_id、baseline_revision、end_use=`shower_water`、instance_id、period_start/end、population_scope=`household_total`、flow_lpm_before、minutes_before、household_shower_count、各输入source_ref/source_kind/observed_at |
| JointIntervention | intervention_id、对应baseline_id/revision、同一instance_id及窗口、flow_lpm_after、minutes_after、effect_refs（流量行动与时长行动的稳定实例引用）、输入来源/是否用户明确选择 |
| Bindings | plan_id/artifact_version或规划中的确定性scope版本；用于防旧基线/旧结果错绑。内核只核匹配，不创建Run或伪造产物版本。 |

`household_shower_count`表示该窗口全家实际或明确规划的总淋浴次数，**不是每人次数**，内核不能再乘family_size。若调用方要由人数和频次推导N，应在独立适配器明确窗口天数、单位及推导公式，并保存来源；第一切片不隐式采用52周或假设全年重复。

source_kind建议限于已登记的用户自述、用户确认、计量输入或显式情景，不能凭字符串“measured”就升级结果为核证收益。实际对话原文/精确地址不进入研究导出；source_ref为受控内部证据引用，不复制原始私密材料。

输出建议独立版本，不复用旧summary：

```
schema_version: 1
scope: shower_water_joint_estimate_only
status: estimated_from_explicit_inputs | unknown | rejected
baseline_id / baseline_revision / instance_id / period / bindings
metrics.water_m3:
    before_value / after_value / combined_saving
    independent_reference_sum / overlap_amount
    unit: m3
metrics.kwh / carbon_kg / cost_cny / net_cost_cny: unknown
formula_id: shower_flow_duration_conservation_v1
input_evidence_refs / assumptions / unknown_reasons
verified_savings: null
```

单个端用途water_m3已知不使全方案总额已知。缺失的电/碳/费用/成本必须各自为unknown，不填0。零用水差值和未知不同；结果不能从schema1 reference_sum继承出来。

## 联合公式与防重叠合同

当同一窗口的次数N不随两个措施改变时：

- V0 = q0 × t0 × N ÷ 1000。
- V1 = q1 × t1 × N ÷ 1000。
- ΔV_joint = (q0 × t0 − q1 × t1) × N ÷ 1000。
- 两项独立参考分别为(q0−q1)×t0×N/1000和q0×(t0−t1)×N/1000。
- 当q1≤q0、t1≤t0时，独立参考之和减联合值等于(q0−q1)×(t0−t1)×N/1000，不能重复计入。

这些等式是单位换算与代数恒等式，不是花洒改造的经验节能率，更不是效果实测。只有输入对应同一用水活动、同一窗口、相同N且措施作用方式符合此定义时才适用。若措施改变次数、温度、混水比例或有补偿行为，该模型覆盖不足，不能继续套用同一N声称收益。

**合成反例**：q0=9、q1=6 L/min，t0=8、t1=7 min，N=100次。V0=7.2m³、V1=4.2m³，联合节水3.0m³；独立参考2.4+0.9=3.3m³，多算0.3m³。该数值仅作为待执行测试预期，当前没有运行内核。

顺序归因不唯一：先改流量，时长的边际节水为0.6；先改时长，流量的边际节水为2.1。联合值相同，逐项分摊不同。第一切片输出共同组结果和代数重叠项，不替用户选措施归因顺序或静默引入Shapley分配。

## 输入、未知和异常守卫

1. ID、版本、实例与窗口一致；不把同一模板ID当同一设备。不同设备不能只凭模板名称就共用基线或自动相加。
2. 数值必须为真实int/float且有限，拒bool、NaN/Infinity、数字字符串、负次数和负流量/时长。N允许0，返回真实0而非缺数据。
3. 缺字段/来源、来源已撤回、时期/单位不匹配、缺目标值时为unknown，列确切原因。非法形状、矛盾版本或重复effect实例为rejected，不静默去重后改变用户方案。
4. 首切片只承诺非增加措施(q1≤q0、t1≤t0)。若after更大，不夹成0节省，应明确不属于此节水合同；后续若支持有符号净变化，单独定义result schema及消费者，不能送入只接受非负值的旧quantified_fields。
5. 差值在[0,V0]内；不通过无来源封顶来“修复”输入错误。round只在最终显示执行，核算留精度；使用代数等价/容差规范验证浮点结果而非机械逐位相等。
6. 同一事件/实例重复提交不重复累计。相同baseline_revision+干预集合重算结果一致；更正生成新revision并使旧投影失效。
7. 相同q/t及窗口下，家庭人数字段变更不应再次乘N；若人数意味着原N不再适用，适配器先重新确认或标未知，不伪造新的淋浴次数。

## 费用、热水及全计划的后续条件

- 仅有水价单值不足以证明真实账单差额。固定单价且明确适用窗口/套餐时，可另做显式线性情景；有阶梯、固定费、污水费或跨档时，要对完整家庭计费活动分别计算C(V0_total)−C(V1_total)。不能用单端用途节水量乘首档价称实际省钱。
- 电热水需要热源、混水/热水比例、进水/目标温度或温升、有效效率及计量边界。原shower_scenario默认温升/效率只能继续叫情景，不能视为新增联合模型的已知住户参数。此切片不计算kWh/CO2。
- 采购/安装/维修成本与持续运营节省分开；缺成本不能默认0后输出净收益。净首年收益至少依赖可比时期、费用节省和一次性成本，回收期对零/负净收益要有明确状态。
- 计划中其他行动仍未分摊时，full/variant/周子集只显示本组已计算、其他部分未知，不能把partial_total写成整个方案总额。由所有消费者显式支持新版本后，才替换旧暂不合计表现。

## 待实现用例（当前未执行）

| 类别 | 用例 | 独立预期 |
|---|---|---|
| 正常 | 合成9→6、8→7、N100 | 联合3.0，独立3.3，重叠0.3 |
| 正常 | 只改flow或只改duration | 等于对应单项，重叠0 |
| 正常 | 两项顺序置换 | 共同结果/绑定不变，不伪称分摊唯一 |
| 边界 | 两项都不变；N=0 | 已知0，不转unknown |
| 边界 | q1或t1为0 | 数学量守恒，产品不自动推荐停止必要用水 |
| 边界 | 小数/很大有限值导致乘积非有限 | 拒绝或unknown固定原因，不能输出Infinity |
| 异常 | 缺before/after/N或source | unknown且不写旧combined_value |
| 异常 | bool、数字字符串、NaN、负数 | rejected；异常不改变输入/方案 |
| 异常 | 跨设备、跨窗口、旧revision、重复effect | rejected/unknown按固定分类，不合并 |
| 反例 | after值增加 | 不夹0、不报告节水成功 |
| 消费 | 本组已知+另一个未知组 | 全计划仍unknown、已知部分单列 |
| 纠正 | 用户撤回流量值或目标值 | 旧联合投影失效，不沿用已缓存节省 |

### 分层验收

P1：纯合同/公式内核及离线合成用例，可立即设计实施；不依赖真人数据或新经验参数。P2：版本绑定、家庭输入、产物/variant/历史/周子集消费者一致性和缺失补数，需独立接线测试后限定发布。P3：真实住户基线、长期实际执行和费用/热水/碳实测，必须有经许可的真实材料、可比窗口与计量条件，不能通过“测试数多”替代。

当前没有选定新默认参数、模型、排序或归因方法。若未来需要假设的目标流量、舒适阈值、效率、采纳概率等，按用户既定审阅流程列具体方案决定；旁路内核所需显式输入可以先实现，不应以缺真实样本阻挡全部工程。

## 状态与可复核限制

本文件仅完成审查/设计，未运行新公式、未实现接口、未接消费者、未部署、未证实真实家庭节水或减排收益。主会话第61轮候选可能包含当前combination保守实现，但本文内容不会自动进入该候选。后续若实施须新操作记录、正常/边界/异常结果及受管限定发布证据，再更新A06状态。

## 主会话追加的实施范围

主会话随后明确授权仅新增`src/agent/energy/joint_water.py`及独立测试，不改combination/planner/models或当前61候选。为显式覆盖反弹增耗，旁路结果允许有符号combined_saving，并以`estimated_increase`状态单列；负值不夹0、不送入旧非负summary，verified_savings始终None。对应第4条的“第一切片只承诺非增加措施”由本条扩展，物理流量/时长/次数仍非负，同N限制保留。

具体第一版采用日期型半开窗口`period_start/end`（YYYY-MM-DD）、整户事件数、显式单位映射`flow=L/min,duration=min,count=household_events`；前后均提供次数，变化则unknown。每个数值输入证据含source_ref/source_kind/observed_on/state，active才参与，scenario只标情景不升级实测。effect_refs为唯一effect_id+kind(flow/duration)列表，一个kind不能有两个效果；改变的维度必须有对应引用。bindings包含plan_id和正整数artifact_version；所有ID为有界opaque字符串。函数只返回白名单投影，输入不变，无存储、模型或网络副作用。缺项固定unknown、非法形状/数值/矛盾绑定固定rejected。测试执行和结果另记operations，不把本段实施授权当作已实现。

### 续作审查补充

2026-11-14：整户次数须按原始整数严格比较，不能先转float再判断相等；例如2**53和2**53+1在float表示下相同，却属于次数改变，必须unknown。保留原整数参与同一N检查，有限性和可计算范围另行校验。新增此反例、全部必填字段、原始类型与输出副本/证据撤回及版本纠正用例，再以禁网络/数据库的独立纯模块环境执行，保留修前红测试。此任务仍仅实现P1旁路，不接旧summary或生产。
