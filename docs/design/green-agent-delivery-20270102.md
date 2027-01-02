# 工程实施清单与验收手册

[主计划](green-agent-roadmap-20270102.md) · [方法与样例](green-agent-research-20270102.md) · [核查记录](../operations/green-agent-planning-20270102.md)

## 1. 排期与责任

24 项任务，合计 76 人日。两人 × 每周 4 个有效人日 × 12 周 = 96 人日，留 20 人日处理接口联调、返工和未知依赖。里程碑是规划窗口，非承诺日期。表中角色为责任方向，路径按仓库缩写，agent、server、carbon 和 user_profile 等 Python 目录位于 src 下。未存在的工具与接口均为拟建。

**依赖用于最终验收。** 接口冻结后，前端可用固定响应先行，算法可用样本先行。M1 建议一人按 B01→B02 顺序实施，另一人先做 C01 和 B03 的页面，最后两天联调。M2 一人做 C02→C03，另一人先做 B04 再做 C04。若延期，先保留账单比较、来源和撤回，推迟设备和消费扩展。每个候选均执行 H01、H03 的对应检查，无需等待整个路线图结束。

### M0　可信入口　12 人日

| 任务与责任方向 | 人日 | 验收依赖 | 改动入口与交付物 | 最小验收 |
|---|---:|---|---|---|
| A01 权限与候选契约（平台） | 3 | - | skill_router.py、tool_dispatcher.py、skill_orchestrator.py。冻结 34 个注册名和五条请求，核准宿主、包内和 MCP 命名空间，增加 skill_contract_checker | 两处旧名有明确映射或移除；空交集和拒绝路径调用数均为 0 |
| A02 阻断跨年误用（政策） | 3 | - | scripts/mcp_green_domain_server.py、energy/policies.py。policy_validity_checker 与 regional-policy-matching 先支持年份、地区、品类、资格、出处和缺失原因 | 过期规则、待核资格不计入确定收益；2026 历史可回放，2027 规则送审 |
| A03 原子技能与编排包对账（平台） | 4 | A01 | skills/、packs/、src/skill_market/。比对 13 份本地原子包，对政策 4 步补定义、权限、说明和失败示例，逐个审查 | 17 个步骤逐个对应实现或显式标缺，未审核不加载。用户覆盖不提升平台权限 |
| A04 授权与证据公共字段（后端） | 2 | - | agent/confirmation.py、energy/delegation.py、server/routers/private_sync.py。定义会话身份、用途、动作、确认内容、版本、幂等和撤回字段 | 家庭只看不存即使已确认也禁止写入；变更金额后旧确认失效 |

### M1　两期比较　13 人日

| 任务与责任方向 | 人日 | 验收依赖 | 改动入口与交付物 | 最小验收 |
|---|---:|---|---|---|
| B01 账期识别和校对（数据） | 3 | A04 | agent/tools/bill_and_label_ocr.py、server/routers/bill_ocr.py。扩充 OCR 候选字段、人工补录、脱敏表计代号和估抄提示 | 日期模糊需校对；重复周期和峰谷超总量阻止无提示通过 |
| B02 两期账单对照（算法） | 3 | B01 | agent/energy/、agent/tools/energy_bill_compare.py。输出总量、日均、费用、可比状态，保留未解释金额 | 310/31 与 280/28 的日均变化为 0；0 基数比例为空，周期不明不归一化 |
| B03 家庭节能复盘入口（前端） | 4 | B02,A01 | web/energy.html、plugins/green_lifestyle.py。接入 energy-saving-verification，核对来源、比较、解释和退出，先无持久化预览 | 四视口可更正和手填，切换用户后上个会话迟到响应丢弃 |
| C01 版本化因子与来源（核算） | 3 | A02 | config/carbon_factors.json、src/carbon/accounting.py。扩展 electricity_factor_for，提供 carbon_factor_registry 查询与版本差异模式 | 2023 两版 100 度相差 0.04 kg CO₂，旧报告仍可复现；CO₂ 与 CO₂e 分列 |

### M2　个人碳账户　13 人日

| 任务与责任方向 | 人日 | 验收依赖 | 改动入口与交付物 | 最小验收 |
|---|---:|---|---|---|
| C02 账本证据与版本关系（后端） | 4 | C01,A04 | src/user_profile/persistence.py。扩展现有事件表关联和活动期索引，幂等写入、替代与撤回，保留旧查询 | 并发重试仅一条生效，同键异参冲突；旧记录日期未知不伪造活动月 |
| C03 个人碳账户与解释（产品） | 3 | C02,B03 | src/carbon/、agent/skills/、现有报告入口。personal-carbon-account 调用原账本读服务，加跨来源去重、重算差异和确认入账 | 同户总表 300、分日 300、车充 40 只计总表 300；边界冲突转待核对 |
| C04 地方凭证关联（核算） | 2 | C02 | agent/tools/carbon_inclusive_ledger.py。增加平台和订单代号、方法版本、精度、凭证状态和差额来源 | 上海情景差额 −1 g，重复导入无新增抵扣，未连平台绝不显示官方验真 |
| B04 测量与验证离线实验（算法） | 4 | B02 | agent/energy/estimation.py、独立评测目录。energy_baseline_estimator 只读回放，对照同期日均和气象校正，输出区间 | 时间留出无泄漏，重大变化或样本不足降级；区间跨零不报确定节省 |

### M3　出行与复盘　13 人日

| 任务与责任方向 | 人日 | 验收依赖 | 改动入口与交付物 | 最小验收 |
|---|---:|---|---|---|
| D01 班次与接驳联合求解（出行） | 4 | A01 | agent/travel/rail_tickets.py、time_bound.py、trip_carbon.py。multimodal_trip_optimizer 枚举直达样本和接驳，输出可达、不可达和待核验 | 08:57 过闸赶不上 08:55 停检，缺证据不标可达，跨日和异站有反例 |
| D02 门到门呈现（出行） | 3 | D01,C01 | agent/travel/handler.py、packs/low-carbon-travel-pack/。door-to-door-travel 接入行程，展示出发余量、末班风险和碳排覆盖范围 | 样本不足保留车次；末段缺失展示小计。返程不直接复制去程 |
| E01 行动机会与复盘（数据） | 3 | A04,C02 | agent/energy/tracker.py、agent/decision/exposure_ledger.py。behavior_adherence_analyzer 加入计划机会、独立行为标识、缺失与撤回 | 7 次样例完整率 2/7，原鼓励指标 3/4；跨行为不补齐 |
| E02 排障建议与暂停（行为） | 3 | E01 | agent/behavior_closure.py、energy/personalization.py。behavior-change-review 先用合成轨迹测试提示，提供纠正、暂停和退出入口 | 未授权不分组；退订后 0 条新提醒；缺反馈不降低画像评分 |

### M4　数据接入与使用成本　13 人日

| 任务与责任方向 | 人日 | 验收依赖 | 改动入口与交付物 | 最小验收 |
|---|---:|---|---|---|
| F01 电表文件导入预览（数据） | 3 | C02 | 独立 meter_import 适配器、家庭节能页。统一区间量、累计量与功率，计量单位转换、缺口与回补 | 100→103→106 增量 6，重复导入不增长；换表待核，缺口不填零 |
| F02 家庭侧只读 MCP 原型（集成） | 4 | F01,A04 | config/mcp_private.yaml、独立家庭侧适配器。home_energy_read 只返回授权汇总和覆盖率，固定端点、实体范围和响应上限 | 拒绝任意主机与控制动作，撤权期间响应丢弃。隔离无法保证则仅保留 CSV |
| F03 已有连接器验收（集成） | 2 | A04 | config/mcp_private.yaml、agent/travel/outdoor.py。分别回放和风过期及解除、CalDAV 读写冲突、Obsidian 新建与越权 | 模拟和实连分栏，预警缺失不表示无风险；缺凭据显示未连接 |
| G01 家电选择与光伏机会成本（算法） | 4 | C01,A02 | agent/tools/ev_and_smart_home_scheduler.py、消费工具。appliance_lifecycle_cost 与换新建议，光伏余量用合成输入做组合计价原型 | 维修 1800 元、换新 2700 元；共享余电算例 2.2 元，禁用后原排程不变 |

### M5　集成与发布准备　12 人日

| 任务与责任方向 | 人日 | 验收依赖 | 改动入口与交付物 | 最小验收 |
|---|---:|---|---|---|
| G02 食品商品证据卡（核算） | 3 | C01,C03 | agent/tools/diet_consumption_lca.py、skills/low-carbon-diet-consumption/。明确功能单位、组均值、来源、损耗及完整产品报告和家庭用电的重叠 | 同组无法细分时说明，缺因子留空，等重替换不声称营养等价 |
| H01 集成与离线回放（测试） | 3 | A03,B03,C03,D02,E02 | tests/、隔离发布副本。对每个候选模块跑契约、反例、历史兼容和四视口检查，输出差异表 | 必测项全通过；缺外部授权单列未验证；未就绪的可选模块不进入候选 |
| H02 实验预注册草案（研究） | 3 | E02,B04 | 研究方案与脱敏指标字典。锁定假设、机会分母、主要结局、对照、样本量依据、流失和退出处理 | 他人按字典复算合成轨迹，真实招募与策略上线仍关闭 |
| H03 冻结、回退和证据归档（发布） | 3 | H01 | 受管发布脚本、docs/operations/。按模块冻结来源、复核迁移、备份、演练关闭和回退，核对匿名与本人边界 | 仅发布通过相应验收的模块，完整性和恢复验证有记录，线上无真实数据试写 |

## 2. 第一周可以直接派发的工作

| 时间 | 工程线甲 | 工程线乙 | 共同检查 |
|---|---|---|---|
| 第 1 个工作日 | 固定实际发布清单与注册名，保存 5 条脱敏路由回放 | 固定 2026、2027 规则原文、发布日期与交易日测试样本 | 不加载生产密钥，记录工作树与发布版差异 |
| 第 2 个工作日 | 对照候选、模型可见、实际调度和持久化四层，设计空许可拒绝测试 | 统一条款状态和资格缺失原因，给旧调用保留安全降级 | 先写会失败的回归断言，核实反例可复现 |
| 第 3 个工作日 | 统一注册名和空集语义，回归严格包与动态发现 | 增加按年份和地区核对的入口，历史查询带规则日期 | 交叉审查，不放宽脚本权限或将旧优惠视为确定收益 |
| 第 4 个工作日 | 审查 13 个本地技能验收证据、权限及当前发布差异 | 定义账单确认内容和只看不存策略 | 冻结 B01、B02 样例，列出未审核来源和待决项 |

## 3. 最小数据与调用契约

下列为接口草案，供测试驱动实现。新工具均须具备 `name、description、parameters、execute`，参数校验覆盖类型、有限数、范围、数组上限、单位和版本。内部服务与模型可见工具分别登记。未显式暴露的写动作保持服务端控制。

| 对象或操作 | 必需字段与约束 | 输出或失败语义 |
|---|---|---|
| BillPeriod | meter_alias、start、end、timezone、measurement_scope、read_type、energy_kwh、source、revision。金额和峰谷可缺 | 校对前只作为候选。天数由日期推导。重叠、换表、估抄分别标记 |
| energy_bill_compare | previous、current、可选 tariff_ref。限同一表计和口径 | comparison_status、days、total_delta_kwh、daily_delta_kwh、cost_delta_cny、missing、reasons。未满足基线条件时 saving_estimate 为 null |
| resolve_factor | activity、region、reference_year、boundary、as_of、可选 pinned_version | factor_id、version、published_at、value、unit、gas、source_url、source_page、selection_reason。未知保留 null |
| ActivityEvidence | 账户由服务端注入。event_id、occurred_from、occurred_until、recorded_at、scope、channel、source_ref、revision、supersedes、withdrawn_at | 同一账户同键同载荷返回原结果。异参冲突不覆盖。更正需引用当前版本。统计按有效版本去重 |
| Claim | event_id、record_kind、evidence_type、boundary、gas、factor_version、amount、uncertainty、calculation_version | 计划、自报、计量、模型估算和外部证明分别表达。沿用旧表有效枚举。计量来源放在新关联层 |
| TripSegment | service_date、timezone、station_ids、time_range、connection_rule、fare、availability、distance、source_time | reachable、unreachable、needs_check，输出余量区间、缺证据段和可比性标记 |
| PlannedOpportunity | household_alias、action_id、plan_version、scheduled_at、opportunity_id、decision_id、outcome、event_time、revision | 完整、部分、明确未做、无机会、未回复、技术缺失互斥。研究分组与同意状态单独保存 |
| policy_validity_checker | purchase_date、jurisdiction、category、grade、price、rule_version、可用资格材料 | 规则状态、待核项、规则试算额和来源。实际申领状态单列 |
| home_energy_read | 仅绑定账号可请求经授权的通道、周期及粒度。地址、凭据与实体映射由家庭侧固定 | 分时总量、覆盖率、单位、来源时刻及质量。无权限时拒绝，缺数据不填零 |

**示例输入与期望输出。** 两期使用同一合成表计和购电边界，输入不含用户 ID。前端按会话校验预览归属，试算过程无入账副作用。

```json
{
  "previous": {"meter_alias":"demo-A","start":"2027-01-01","end":"2027-02-01","timezone":"Asia/Shanghai","measurement_scope":"grid_import","read_type":"actual","energy_kwh":310,"source":"manual","revision":1},
  "current":  {"meter_alias":"demo-A","start":"2027-02-01","end":"2027-03-01","timezone":"Asia/Shanghai","measurement_scope":"grid_import","read_type":"actual","energy_kwh":280,"source":"manual","revision":1}
}
```

```json
{
  "comparison_status":"descriptive_only",
  "days":[31,28],
  "total_delta_kwh":-30,
  "daily_delta_kwh":0,
  "cost_delta_cny":null,
  "saving_estimate":null,
  "missing":["billed_amount","baseline_history"],
  "reasons":["different_period_lengths","insufficient_history_for_attribution"]
}
```

建议显示“本期少用 30 度，账期也少了 3 天。两期日均都是 10 度。当前还不能判断节能措施的效果。”

## 4. 授权与数据生命周期

1. **先判断动作是否允许，再判断是否需要确认。** [通用确认函数](../../src/agent/confirmation.py)与[家庭委托枚举](../../src/agent/energy/delegation.py)对数字 3 的约定不同。禁止把原始数字跨模块透传。新接口使用具名权限，家庭 ECHO_ONLY 和权限读取失败一律禁止保存。当前没有证据表明线上发生越权。
2. **授权随内容变化。** 会话、目标、动作、输入摘要、对象版本、有效期及一次性确认标识绑定。更正金额、换目标或换账号须重审。服务端在写入事务前复核，重复提交仅返回原结果。预览中取消不写入。外部请求已发但结果未知时显示待核对，先读回再决定，不盲重试。
3. **权限取交集。** 包、技能、平台、环境和用户逐层收窄。同一阶段任一明确空集合均禁止该阶段工具调用，缺省配置沿用宿主既有策略。禁止发现工具、MCP 追加或兜底重开权限。切换技能时撤销旧步骤许可。市场说明可读不等于允许执行。
4. **数据最小化。** 手工账单与会话派生事实分开存，保留来源键。会话删除仅影响其对应派生链。新增证据层、报表缓存、研究副本和计划任务须纳入删除清单。对照 [DeletionProof](../../src/memory/deletion_proof.py) 机制，任何未清理项保留部分完成状态，禁止依据旧缓存恢复数据。
5. **故障隔离。** 账户退出时清空预览并作废旧请求，来自旧会话的迟到响应不得回填。源端撤权立即拒收后续结果。参考[沙箱核查](../operations/sandbox-audit-20270102.md)，本计划仅用已审宿主实现和数据型技能包，隔离条件不足时禁止运行用户提供的脚本或将敏感数据交给通用计算环境。

## 5. 验收、发布和回退

**已有回归起点。** 以下命令供实施人员在隔离副本、临时 DATA_DIR 和无真实业务密钥的环境中运行。本次编制计划没有执行这些产品回归。增补测试按任务号命名，必须先复现缺口再修复。

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONUTF8 = '1'
python -m pytest tests/test_progressive_skills_20270101.py tests/test_capability_integration.py tests/test_pack_editable_atomic_skills_20270101.py -q
python -m pytest tests/test_carbon_ledger.py tests/test_carbon_tools_accounting.py tests/test_bill_and_label_ocr.py tests/test_lifestyle_capabilities.py -q
python -m pytest tests/test_rail_mcp_20270101.py tests/test_comparable_carbon_20261213.py -q
$env:RUN_BROWSER_TESTS = '1'
python -m pytest tests/test_bill_ocr_ui.py -q
```

| 检查面 | 必需证据 | 拦截条件 |
|---|---|---|
| 权限 | 自然语言、显式技能、已审包、未审回退、旧摘要、权限空交集、A→B→A、动态发现。记录候选、可见工具、实际调用和最终写入 | 拒绝动作被调用、其他账号可见、未确认写入、退出后仍投递，任一发生即停止 |
| 核算 | 合成与人工独立复算，覆盖未知、负差、单位转换、历史版本、跨月、并发、更正、撤回 | 双算、混算、把未知写成零、改写历史、把打卡当实测，任一发生即停止 |
| 可用性 | 浏览器四视口、会话过期、服务缺失、人工更正、离线降级 | 核心操作无法完成、旧用户预览泄漏、未配置状态伪装已连接 |
| 模型与研究 | 时间留出、冻结对照、误差与覆盖率、可评估率、缺失原因和负面样例 | 无审定阈值、样本不足或无法解释差异时不切换模型。真实研究另行审查 |
| 外部授权 | 逐连接器记录用途、匿名样本字段、调用次数、预算、响应时间和失效方式 | 缺授权仅允许模拟，不能把模拟记为实连。真实连接不得复用历史额度 |

**数据库和发布。** 先用脱敏结构和合成数据演练增量迁移。旧字段、旧读路径和旧报告保持可用。新证据与活动记录同一事务提交。迁移失败回滚事务，新增索引和字段不立即删除。发布前读取当时真实受管清单，冻结允许文件差集与 SHA，独立校验副本，热备并检查数据库，记录前一指针及回退动作。保持现有域名、命名隧道、端口和生产目录。匿名验证与隔离账号业务验证分离。

**回退顺序。** 停止受影响模块的新写入及提醒，取消任务并推进撤回版本，切回前一核准的可读路径。旧路径若不能识别撤回与替代关系，保持相关聚合只读停用。若产品异常继续，按当次发布凭据切回上一受管版本。不得盲目恢复旧数据库、复活已撤回内容或重新开启有权限缺陷的路径。按发布记录对账新写入，复验服务、登录边界及新旧报告。

## 6. 后续候选与启动条件

- **跨账号家庭协作**需要邀请接受、分项可见、家庭总表所有权、成员退出和历史授权规则。先设计双人隔离试验。
- **充电桩实时可用性、公交到站、航班和长途客运**需要运营商或主管渠道的稳定接口、数据有效期和许可。缺来源时只能列站点或时刻表。
- **地方平台验真**需要授权接口、方法版本及撤销查询。只对账不签发。**条码、菜谱、剩食与回收**需要功能单位、来源授权和品类覆盖评测。
- **光储联调、反弹效应、多目标优化与策略学习**先有足够测量、对照和长期反馈，再做离线实验，遵循[检索与决策研究约定](retrieval-evaluation-jev-learning-plan-2026-10-15.md)。当前不改模型、偏好权重、在线排序或控制设备。
- **飞书、Notion、可穿戴设备**按用途新增时另做权限隔离。已有私人接口未完成真实联调前，不扩大外发范围。
