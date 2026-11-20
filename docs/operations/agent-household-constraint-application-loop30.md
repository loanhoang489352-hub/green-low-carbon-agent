# 第三十轮：家庭候选约束的实际应用与来源记录

2026-11-02，Asia/Shanghai。依据[先行设计](../design/agent-household-constraint-application-loop30.md)、[11项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，26新增/160相关、独立窄审及实际release累计候选通过；未部署，A04及11项未整体完成。** root为唯一完整候选执行器，两个实现子任务和一个独立审查仅跑限定窄测。前置调查发生平台用量中断，原提示16:16后重试；08:17:43 UTC正常恢复原配置，无换模型/绕限，恢复前没有产品改动。

## 已实现与适用范围

新增纯constraint_application模块，把EnergyPlanner原候选筛选移入可核对执行函数，同时产出每个已提出模板候选的kept/excluded/not_considered及固定reason、组合排除命中标志。原去重、already_doing|excluded_actions、设备/气/滴漏/白炽灯/26℃条件、非明确电热水器、先[:12]后comfort、原action值/估算/排序/Jev保持。未提出的候选不谎称已评估；容量未考虑项不称舒适排除；温度原短路未可达时不为审计新做float转换。blocked保留原5种实际GUARD（含MISSING_INFO），明确not_evaluated，无虚构排除。

记录仅含已知行动ID、必要的规则布尔/priority枚举/既有温度条件结果、固定状态/来源以及plan/run/task身份；不复制账单/住址/设备自由文字/原始消息/Wiki/密钥。normalizer严格字段、类型、枚举和身份，并按原输入重放规则核对decisions/kept_ids；来源priority须与实际规则值一致，overridden布尔不能自造。正常记录解释候选筛选，不代表最终排序、最优、净收益或实测。

EnergyHandler.prepare以实际merge阶段建立安全来源：本轮明确 > 当前合法任务priority_overlay > temporary_overlay > resolve_profile提供值。匹配_evidence严格值/类型、chat_explicit/user_form、confirmed/estimated才相应标记；旧/坏/缺证据保持unconfirmed/unknown。记录prepare实际读到的profile_updated_at，不用propose随后写回版本冒充先前输入；无正式revision不编造。新应用记录在generate_plan实际完成后绑定plan_id、可用Run/task/version并冻结；模型/adapter篡改即validate拒绝保存，原动作守卫保持。

Wiki/inferred的not_used_by_rules只指纯规则模块没有直接读取独立背景上下文。旧resolver已提供的未确认priority仍可能触发原规则，本轮不静默更改该行为，明确标resolved_profile/unconfirmed；不能据此声称已治理所有上游推断影响。其他硬件输入也只记resolved值，不全部叫确认事实。

EnergyPlan尾部可选字段默认None，旧无记录的to_dict不增加key。新记录严格复制并绑定外层plan ID；household原plan_json自然保存、load_plan读回仅接受record/JSON/query三个plan ID一致，坏可选记录省略但保旧plan/行动。新严格序列化前移到_get_conn/任何UPDATE之前，坏新记录不修改旧active。无DDL/新表/回填。旧EnergyPlanner列式save/load仍无此记录持久化合同，明确legacy；本轮不是完整PlanArtifact迁移。

同源记录随正常personalization.energy_plan及顶层constraint_application交付，命令原canonical/hash自动保存并重放。固定排除摘要列出实际模板标题及原因，正文/STM保留；原卡schema/TodayCard/前端没有扩张。冷历史仍只投影原正文/卡片，不新增任意personalization结构化投影。blocked仍不新存plan/report，preview有解释但不存，取消保留原写入边界。

## 实际验证与失败

- 修前正常planner/真实增强入口缺应用记录2例均失败。主首23项19通过4失败，均暴露摘要只有理由没候选，用户无法看出哪些候选未纳入；随后按模板标题分组说明。初套中的query_cache跨隔离目录单例被连接守卫拒绝，未写到其他目录；新测试夹具每例清单例并绑定当前tmp目录。扩展26项全通过/9.86秒，含单字段舒适对照、原行动数值、实际来源顺序、确认/estimated/legacy、read版本、任务约束、Wiki有无、存取/owner/重放/篡改/preview/取消及JSON/SSE/jobs。
- 规则实现者先保4真失败：遗漏既有MISSING_INFO、摘要无候选、provenance值与inputs不符、false overridden。修后52项窄测通过：冻结旧filter AST原语句对照、原真实planner行动值/顺序/总量对照、组合双命中、原cap-before-comfort、未知设备与温度短路等；实现者自测不冒充独立质量评测。
- 存储实证1失败：坏incoming active记录序列化失败返回False，同conn旧active却已pending变completed，后续正常draft commit会一并提交。冻结原源/观察值，JSON校验前移后原例1通过，旧active与in_transaction均保持。另6个record/外层/query绑定修前失败保留，live拒绝、load仅省可选记录后全部过；最终19项存储小套通过/1.14秒。共7个旧/初版边界失败有原XML，非线上事故。
- 真正独立审查14项首次workspace通过，再在candidate包路径守卫下同14项通过/4.42秒，不累计为28。初套用工作区dirty policies与冻结旧/新同配置对照，已明确局限；候选复查确认5产品路径及actual-release policies。检查实际prepare三层overlay/读取版本、冻结旧filter/旧planner、坏记录不打开writer/无pending旧active、旧/坏/foreign optional和语义合法但被替换记录拒绝。10来源前后不变，无独立新增阻断缺陷。

主要命令（合成账号、SQLite、受控provider，无真实请求）：

```text
.venv/Scripts/python.exe -m pytest tests/test_household_constraints_loop30.py -q --junitxml=.dev-run/architecture-loop30/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_household_constraints_loop30.py tests/test_energy_handler_loop12.py tests/test_energy_personalization.py tests/test_energy_no_hallucination.py tests/test_profile_context_core_20261022.py tests/test_command_receipts_loop8.py -q --junitxml=.dev-run/architecture-loop30/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop30/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop30/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop30/run_candidate.py
```

相关160项全通过/33.57秒（61次旧utcnow调用警告）。完整actual-release叠加53文件（31新增含2离线evaluation）、70模块1912项：**1908通过、4跳过、94警告**，291.47秒；94为原76加新26例中的18次既有utcnow调用，没有改时间函数掩盖警告。26新专项均在完整XML通过，loop新增累计1082。8类39foundation全部通过，11model/10tool admission、65受控transport；contract_passed=true，**release_eligible=false**。不从数量/耗时推断性能、推荐有效率或自然人收益。

4冻结输入与实际release/loop29相同，指定函数/新增字段/import之外AST保持，其余48前轮来源SHA保持；53工作区/候选与原release目标、harness/spec/正式tests/旧codec fixture及5产品独立候选SHA核对。其他dirty政策/因子/KB未带入，原检索/Jev/模型/排序/预算配置保持。

汇总：[cycle30-result.json](evidence/architecture-loop30/cycle30-result.json)、[完整XML](evidence/architecture-loop30/candidate-tests.xml)、[26例](evidence/architecture-loop30/new-tests-from-candidate.xml)、[foundation](evidence/architecture-loop30/task-gate-report.json)、[兼容与范围](evidence/architecture-loop30/compatibility-check.json)、[独立审查](evidence/architecture-loop30/independent-audit/independent-review.md)、[证据SHA](evidence/architecture-loop30/evidence-sha256.json)。

## 部署、回退和剩余依赖

未部署/生产迁移/重启/真实模型或地图请求，旧4次额度未复用；实际release仍20261013-002655-93aa2b，greenagent.top/data-prod/8001/命名隧道/网络和受管限制保持。localhost/子进程测试经正常require_escalated审查，没有审批拒绝/绕过。回退只处理4既有产品来源+新模块，既有plan_json/消息/命令不删、不回填假记录，不整包覆盖dirty。

A04其他事实逐字段版本/旅行步行与全程约束、token预算和真实有/无画像Wiki效果尚未完成；本轮有/无Wiki仅证明纯规则不受背景文字影响。A06端用途/措施重叠、A09完整产物和结构化历史/各视图、完整恢复/保留/跨库交付、其他领域/完整门禁与限定发布仍待。原auth及家庭模型前异常延迟未定位，未伪称已解决。KB K1–K4已批范围可准备，标签/新模型/阈值/排序/真实服务/发布未批部分继续具体表格先审；自然人实测不编造。11项未完成，心跳ACTIVE。
