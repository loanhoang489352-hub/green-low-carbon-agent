# 周行动实例与自报反馈关联：loop33 实现与验证记录

2026-11-02开始，2026-11-03 05时（Asia/Shanghai）完成独立窄审补录。**本轮有限范围已设计、已实现、本地及独立定向验证完成；未部署，11项未完成。** [设计](../design/agent-weekly-action-reference-loop33.md)、[结构性结果](evidence/architecture-loop33/cycle33-result.json)、[SHA清单](evidence/architecture-loop33/evidence-sha256.json)。不能把以下通过数当成11项完成或自然人收益。此前“独立待额度”的检查点及原文档已另存，不抹去中断。

## 实际改动与边界

新增纯 weekly_selection.py，严格固定字段/类型/位置/有限大小的v1引用，canonical UTF-8 JSON摘要绑定真实冻结行动、原选序和源位置；随机实例仅在新周首次INSERT生成。新字段在原 plan_json，与原周/归档同事务提交，没有新表/列。源重复选中ID拒绝，不再静默选最后一项。活动周同有序ID重试保原周/引用/反馈，换周生成新实例；旧周不补造历史，旧二进制留下的无引用自报仍明确 unlinked_legacy。

feedback在原owned周事务内验证可选引用，缺省服务端解析，显式null/错账号周/成员/位置/hash/类型拒写。只存服务端规范副本及client_reference/server_resolved来源；原日期/级别/障碍/同日纠正覆盖和self_reported/verified_savings=None保持。坏optional选择或反馈引用不回显自由附加字段，保原行动和自报基础字段；坏选择拒新反馈，坏引用不作为自动排除依据。实际最新排除条目与建议共用逻辑，历史障碍数不冒作当前排除承诺。

start/feedback从本次事务的冻结row构建响应，提交成功才返回，不再commit后重读另一“最新周”冒作本次回执。真实第二连接在commit后立刻换周的两种场景已验；INSERT触发器/commit故障、NaN/超长/重复源ID全部保旧周且不留错误归档。

HTTP周开启使用原load_owned_plan核canonical行owner，另核JSON plan.id等于请求ID，重复激活也核原周方案；反馈按字段presence透传。周页保存提交同响应实例；计划/今日卡按钮携实际plan_id，错卡不误记给当前周。JS控制合同和DOM stub已验，**未进行新的真实浏览器布局验收**。

引用只证明保存周中的关联，不是授权凭证、测量签名、已审阅内容或完整PlanArtifact。source_position是创建入参位置；无完整源版本重开/当前最新版本保证。没有伪造或补查conversation/Run/task。周与另连接plan激活仍不原子，激活失败会保已提交周，原失败边界有测试；pending/done列表、旧tracker、聊天冷历史及统计仍保旧投影，不称所有反馈入口统一。未新增长期事实、收益账本或自然人基线。

## 验证和实际失败留痕

以下命令均在隔离合成数据库/账号和受控响应下运行，旧周14项另用每例SQLite路径/外网拒绝守卫。没有真实模型/地图服务请求、生产原始数据读取、生产迁移或重启；旧4次额度未复用。

1. `pytest tests/test_weekly_action_reference_loop33.py -q --junitxml=.../baseline-tests.xml`：修前2项真实失败，分别为无实例metadata、HTTP只比JSON owner误接受canonical行归属不符；修后初2通过。首42专项通过。
2. 追加两个真实提示反例：坏selection/entry已停止自动排除，但建议仍承诺下次会排除，2失败保留。先补设计再修共享最新条目/建议，连同跨日纠正扩展为**45新专项全部通过**。原反例及当时来源、首次42项和最终45项XML均保留，不把root检查称独立审查。
3. `.venv/Scripts/python.exe .dev-run/architecture-loop33/run_related.py`：最终候选原 `test_energy_weekly.py` **14通过、7次既有utcnow弃用警告，0.67秒**。原测试未改。45新+组合38+原约束26=109项来自最终累计XML；加14原周共**123个不同相关用例**，重跑不累加。
4. `.venv/Scripts/python.exe .dev-run/architecture-loop33/run_candidate.py`：以实际release构建**63源文件（34新增，含原2离线评估）/73模块**。首次2018项=2014通过4跳过、99既有弃用警告、373.08秒，源码为提示修复前版本；它不覆盖随后发现的提示反例。因产品修复重建后最终**2021项=2017通过4跳过，99警告，310.41秒**。两套源码/输入/原XML分开保留，不合并成两倍通过数。
5. 8类39项基础任务合同通过，11模型/10工具admission及65次受控传输，contract_passed=true、**release_eligible=false**。不是独立任务质量/真实SDK或provider/检索开启/可选引擎验收。
6. 3个冻结输入与loop32一致、59个其他累计源SHA保持；weekly/router限定方法外AST、门户三个允许区块外文本保持。原schema/models/household_store/commands/history未改；工作区dirty政策不带入候选，原因子来自release，旧codec只作原测试fixture。最终工作区/候选/原release目标和测试/harness/spec指纹记录核对。

证据初核曾因心跳TOML整文件SHA变化而失败，原校验脚本/失败输出保留；开始与结束观测的status/kind/name相同且ACTIVE，本轮只调用view，未写调度配置。原文件未完整冻结，不能断定中间具体哪个字段变化。改为再次观测并固定除updated_at外的当前语义指纹，最后核验该指纹与ACTIVE，而非要求平台维护的文件字节永远不变；产品/生产配置及候选SHA校验未放宽。

证据：[修前失败](evidence/architecture-loop33/baseline-tests.xml)、[提示反例](evidence/architecture-loop33/suggestion-counterexample-tests.xml)、[最终专项](evidence/architecture-loop33/final-focused-tests.xml)、[原周](evidence/architecture-loop33/legacy-weekly-tests.xml)、[最终累计](evidence/architecture-loop33/candidate-tests.xml)、[门禁](evidence/architecture-loop33/task-gate-report.json)、[来源](evidence/architecture-loop33/candidate-sources.json)、[兼容核对](evidence/architecture-loop33/compatibility-check.json)。

## 中断、发布与下一步

两个既有预检子智能体曾因平台用量限制中断，原提示在**2026-11-03 02:22本地时间**后重试。05时沿原配置恢复既有两个agent，未更换模型/账号或另起代理绕限。原静态报告不计通过；独立复查的**13项周模块和10项消费者检查首跑均通过，共23项**，没有产品缺陷或夹具失败，没有改产品或重跑已通过的全套。

[周模块审查](evidence/architecture-loop33/independent-weekly/independent-review.md)独立手工canonical核原值/Unicode/-0.0/hash，验证旧周/旧binary无引用、重复start、新周原归档、严格引用拒写、最新坏反馈不回退旧条目排除、feedback commit失败及两种提交后换周回执；13项1.24秒。[消费者审查](evidence/architecture-loop33/independent-consumers/independent-review.md)从候选包真实注册handler+隔离SQL/JSON响应检查owner/id、body身份、presence拒写、重复激活原周/激活失败稳定重试，以及实际候选JS/最小DOM的按钮plan_id、错卡不POST、同响应闭包引用/旧周省略/invalid禁用；10项1.86秒。它没有真实HTTP _dispatch/login/session或浏览器布局验收，不扩大结论。

两组各7来源前后保持，实际导入路径属于最终candidate；四产品SHA与候选清单一致，已知dirty政策仍使用release版本。原本地证据manifest含合成临时DB摘要，正式归档只复制代码/结构结果，不复制DB字节；原清单保留，新增archive-evidence-sha256列可携带子集。本轮局部验证至此完成；完整架构/发布门禁不因此转为通过。下一轮选择有依赖依据的A03恢复/保留删除或A11既有异常延迟/门禁缺口，需先设计再改行为。

本次仅准备本地候选，无受管发布、生产迁移、重启或配置改动；greenagent.top/data-prod/8001/原release/命名隧道/网络限制保留。回退只处理本轮3改1新，旧代码仍能读原JSON基础字段；不删周、反馈/归档或恢复其他dirty工作。生产发布尚需完整验收、限定SHA/备份/回退和受管加载。

用户追问地图时另做[动态地图只读核对](map-dynamic-status-2026-11-03.md)：实际本机生产配置仍关闭JS SDK，凭据存在；旧10006是此前实测，本次无新SDK请求，公网Python配置探针未成功。不把交互底图等同SDK恢复。本轮未改地图行为或开启开关。

A09完整版本产物/权威Run/各视图/跨库交付，A10追加事件历史/基线复测/自然人效果，以及其余领域/独立任务质量/真实服务/可选引擎/完整门禁/限定发布和既有异常延迟仍待。检索/Jev未批事项继续具体表格先审；11项未完成，automation ACTIVE，**本轮局部验证完成不关闭心跳或标整体完成**。
