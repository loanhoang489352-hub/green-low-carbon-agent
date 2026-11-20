# 第63轮后续：联合用水从纯内核到真实产品的最小接线

2026-11-14（Asia/Shanghai），只读定位完成，未修改既有产品。承接[joint-water内核及88项验收](../operations/household-joint-water-loop63-2026-11-14.md)。本文是主会话选择接线阶段的具体依据，不能称本方案已实施/部署。

## 现有输入不足与实际调用点

`models.py::HouseholdProfile`具备`shower_flow_lpm`、`shower_minutes`、`showers_per_person_week`、`family_size`、`confirmed_fields/intake_answers`。其中前两项可供用户核对基线，但没有after目标、设备实例、同一日期窗口的整户N、输入来源日期或稳定基线版本；`from_dict`会过滤未知新字段。不能把同名字段有值或confirmed_fields成员当成新联合合同所有条件齐备。

`estimation.py::shower_scenario`使用一年52周、缩短1分钟、缺流量/频次时区间等独立情景。它可以继续保留其原有标注，但不得拿其输出反推63共同基线，更不能为联合功能自动采用假定after目标。

`planner.py`现有动作`water_bathing_shorter`只有缩短时长；未发现独立更换花洒/降低流量的动作模板。63内核effect_id为本次显式干预引用，不等于EnergyAction.id。不能把两种effect_ref伪装成现有两个已选行动。

现有产品路径：

| 边界 | 当前入口 | 接线时必须处理 |
|---|---|---|
| 保存家庭画像 | `server/routers/energy.py::_save_profile_impl`→`HouseholdProfile.from_dict`→`household_store.save_profile` | 画像字段不能自动容纳新合同，不通过宽泛dict偷渡 |
| 生成HTTP方案 | `_generate_plan_impl`→`EnergyPlanner.generate_plan`→`save_plan_variant` | 三种委托级别echo/候选/保存语义继续生效 |
| 聊天领域方案 | `energy/handler.py::finalize` | 存方案后创建plan_dict、报告、presentation、响应，需冻结同一结果 |
| 方案序列化 | `EnergyPlan.to_dict` | 构建variants和saving_summary，各消费目前只有actions |
| 存储/读取 | `household_store.save_plan_variant/load_plan/load_owned_plan` | 只有plan_id，plan_json会覆盖；没有artifact_version |
| 展示 | `energy/presentation.py::energy_presentation`→`web/energy-card.js`；完整报告与`web/energy.html::renderPlanResponse/renderPlanHtml` | 现有卡片不展示共同用水组 |
| 周子集 | `weekly.py::start` | 从plan.to_dict取快照后只换actions并重算saving_summary；新组不能未筛选就继承 |

`load_owned_plan`先查owner再调用`load_plan`，是两个SQL读取；用于绑定精确revision的新功能必须在同一只读事务获取owner+raw plan_json，不能只把这两个调用当作原子版本证明。

## 建议先实施P2a：真实已保存方案的联合情景预览

此阶段提供真实网页入口与有身份/版本约束的HTTP计算，不改变推荐动作/排序、不写画像或计入实际收益。它比旁路函数多了用户真实访问、现有计划归属/修订、表单、固定错误及迟到响应保护，可独立验收，也不需要新经验参数或真实模型调用。

1. 新增纯服务`energy/joint_water_preview.py`：由调用方传连接或受控仓库；以mode=ro连接+一个读事务固定查询`household_plans WHERE plan_id=? AND user_id=?`的`plan_json/status`。校验JSON owner/id与规范行一致、blocked/坏结构拒绝，不执行`EnergyPlan.to_dict`或重算模型。查询前SQL长度门禁，不因该功能读取无限大JSON；沿用项目已确认容量或单独设计准确上限，不随意引入阈值。
2. 新增已鉴权GET `/api/energy/plan/joint-water-reference?plan_id=...`：返回最小server-issued reference（plan_id、`revision_sha256`=已保存raw plan_json UTF-8字节SHA、supported_scope/缺输入字段列表），no-store；不回传原始profile或来源原文。SHA是乐观并发修订标签，不是安全认证、签名或永久产物版本。
3. 新增已鉴权POST `/api/energy/plan/joint-water-preview`：提交plan reference、显式baseline/intervention、明确用户选择标记。服务再次在同一只读事务核owner+当前SHA，一致才调用63纯内核。客户端body user_id一律不决定身份。缺/foreign计划统一404，未知登录401，结构错误400，旧revision409，依赖故障503；日志仅固定code/trace，不保存原始输入。
4. 不把客户端artifact_version直接当真实版本。P2a返回`preview_reference:{plan_id,plan_revision_sha256,request_id}`，内核`bindings`仅使用服务内确定的预览scope整数版本1并注明它不是计划修订号；响应同时保留真实SHA。若不愿混淆内核字段，可先补内核设计加入明确`binding_scope=preview_schema`，不伪造已存在PlanArtifact。
5. P2a的参考并不证明方案本身已包含两个候选动作。因此UI称“这份方案的联合用水情景试算”，清楚列用户自己选择的flow/duration干预、同一实例/窗口/N；不自动替换water_bathing_shorter，不追加未经过设备适用/守卫检查的动作，不激活/开始周行动。输入逐项明示来源（用户确认/显式情景等），不将单个“measured”选项升为核证。
6. 在`web/energy.html`的已保存plan分支（state.planId、renderPlanResponse）添加入口及折叠表单；echo-only或未保存候选不调用reference端点。字段以当前profile的flow/minutes供用户核对，**不默认确认**；after、设备/窗口/整户次数/来源不预填假设。缺项时列缺项允许稍后补充；结果只显示窗口内本端用途before/after/联合差值/独立参考/重叠、单位与情景标签。总计划、费用、碳、净收益仍未知。金额/碳原汇总不改。
7. UI请求捕获账号、plan id/revision和递增请求序号；切账号/换计划/新请求后清空旧结果，迟到响应不得回显旧数值。所有输入及reason文本用textContent，异常不回显private字段/堆栈。401/409提示重新登录/读取当前方案，不自动重试成新修订。

最小产品文件集合预计：新增`joint_water_preview.py`、修改`server/routers/energy.py`仅注册两新入口、修改`web/energy.html`仅独立预览面板，63纯内核+必要scope合同；独立HTTP/SQLite/UI测试及设计/操作记录。已有profile schema、planner、combination、weekly、排序、业务DB写入可不在P2a改变。发布候选仍以实际release核完整依赖和SHA，不整包dirty上线。

### P2a验收

- 真实隔离HTTP鉴权同owner/foreign/伪造user_id、无计划/blocked/坏JSON、缺字段、超大输入、NaN、来源撤回、旧SHA，均给固定结果；计划原文与DB行在所有预览前后保持（含WAL/两实例更新，旧reference不得用于新行）。
- 同一合成输入9→6、8→7、N100得到3.0/3.3/0.3，窗口非一年时不乘52，人数不再次乘N；只是输入情景，结果不计行为账本/碳成就。
- 真实浏览器已保存方案可打开/补数/试算；未知字段、反弹、改错、切计划/账号、迟到、双击及手机布局覆盖；无SDK/模型调用。
- 所有既有HTTP方案/查看不保存委托、周选择与金额/碳保守汇总回归，非目标SHA保持；准备私有备份和定向回退后再受管发布。

## P2b：持久共同产物与所有消费者

只有P2a通过后才扩展。新增不可变joint estimation子产物，绑定canonical owner、plan_id、raw-plan revision、baseline revision、明确效果选择和payload SHA。输入更正生成新revision，旧结果保留历史但不投影到新计划。重复提交同稳定请求不能累加，写事务同时验证仍是所指修订；不能直接用当前save_plan_variant的plan_id覆盖冒充版本系统。

EnergyPlan新增可选共同组引用、household_store兼容读取；`to_dict`、聊天/完整报告、variants、presentation与week都消费同一冻结投影。variant仅包含全部效果时可展示完整联合组，否则独立重新评估/未知；week不能复制包含未选措施的共同结果。需给新流量干预明确的设备适用/用户选择合同再进入动作池，不能绕原GUARD/排除条件。新组部分已知与旧行动未知合并时全计划继续unknown，保留已知部分，不把3.0m³写成年总额或费用/碳。

P2b还需跨Run/存储故障、回退、历史旧schema、反馈只记执行不记已实现收益的测试。P3则需真实许可数据/计量/可比窗口，工程测试不能替代。

## 当前状态

本轮仅完成只读产品定位和可验收接线设计，未新增路由、表单、存储或参数，未部署、未发模型/地图请求。已有88项纯内核验证不自动覆盖P2a或P2b，A06和完整11项继续未完成。

## 主会话确定的最小实施修订

主会话要求不采用预览scope冒充artifact_version，现将P2a改为真正持久、不可变的联合用水子产物，先接有用API，网页和全消费者随后单独接线。新增`energy/joint_water_artifacts.py`和`server/routers/joint_water.py`，在energy注册中仅接独立注册函数。

子产物表`energy_joint_water_artifacts`存artifact_id（服务器uuid）、artifact_version=1（仅本新子产物，不是旧plan版本）、user_id、request_id、request_sha256、plan_id、plan_revision_sha256及白名单result_json。UNIQUE(user_id,request_id)，不UPDATE/REPLACE已有产物。计划原JSON不变、不追加新字段。原始plan_json的UTF-8 SHA作可比修订引用，不能当签名。所有权与body user_id无关。

创建事务在同一个households SQLite连接`BEGIN IMMEDIATE`内读canonical owner/plan_json/委托级别并核对revision，已有request_id则比较指纹同载荷读回、异载荷409。新请求先生成artifact_id、用version1绑定调用63内核；unknown/rejected只返回未保存原因，不冒建有效产物。level3永不持久化，level2只有confirm=true才保存（确认只涵盖这份显式联合情景，不扩其他操作）。0/1按既有委托可保存。预览路径不建表，实际保存路径幂等CREATE TABLE IF NOT EXISTS后INSERT；mode=rw避免缺库创造空业务库。异常回滚，不修改旧plan/profile/status/账本。缺画像默认1沿既有委托合同；非法已存level失败关闭503，不能把DB错误当默认。

新增已鉴权GET reference（plan_id）/POST创建/GET读取（artifact_id），读取产物按owner返回历史固定结果；若当前plan原SHA变化标current_plan_revision=false，不将历史当当前，不刷新输入/改旧产物。返回no-store，错误固定401/400/404/409/503，私密原JSON/用户正文不回显。SQLite字符串提取前沿项目16MiB容量做SQL门禁，JSON输出allow_nan=false，拒非法数值。库锁/丢表/坏JSON返回固定服务错误。

隔离验收包括HTTP注册鉴权、同owner与foreign、异载荷复用、精确plan SHA变更、同事务并发、委托0/1/2/3、无schema预览、重启读回、原plan字节/行/汇总不变、损坏/缺库、来源与数值异常。采用纯合成SQLite、不发模型/地图请求。实际部署和回退不在此子任务；移除API接线可停止新写，已存表/产物不可删除或交给不兼容消费者。完成后操作记录会明确本API无UI/variant/week接线，仍不能标A06完成。

主会话进一步核定：纯内核调用的bindings.plan_id传真实legacy plan_id，内核artifact_version=1仅在本新子产物计算语境使用。API公开投影把返回值改为`calculation`，其中bindings严格变为`{artifact_id,artifact_version,source_plan_id,source_plan_snapshot_sha256}`，不暴露含糊的旧plan_id+version组合。外层保留artifact_id/version与source_plan_reference；不创造legacy plan_version。不改变63纯函数合同兼容；保存/hash/重放均针对最终公开投影做身份和来源绑定核验。这个真实产品切片独立记第67轮，63仍只表示原纯内核。

为使子产物自身可复算，合法结果另存calculation.inputs白名单数值（before/after流量、时长和整户次数），与已有单位/窗口/来源引用共同冻结；不复制原始body/私密extra、定位或用户正文。SHA不能替代可复算的输入快照。
