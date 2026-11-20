# Loop第十七轮：同步模型有限等待与在途快照

2026-11-01，承接UTC08:47心跳，未启动重叠执行器。先读长期记忆/loop合同/架构审查/台账和实际release，按[本轮设计](../design/agent-llm-wait-loop17.md)实施。**已实现、新专项与累计限定候选验证通过；未部署，A03及11项整体未完成。**

## 实际实现

- 新agent.llm_wait独立4线程有界执行器，沿用既有工具容量惯例且不共用工具池，防嵌套等待互锁。只在有Run时启用；复制同Run/owner/cid/预算上下文，SDK/requests实际I/O仍每次按原llm_transport_attempt计数。没有无限排队，容量满拒绝LLM_CAPACITY且本次transport未启动。
- 6类同步非流式推理与Baidu OAuth迁入有限等待，等待上限取原native timeout与父剩余最小值，按墙钟轮询停止；LLM_WAIT_TIMEOUT与native TimeoutError分开，前者锁存并拒绝mock/重试，后者保留既有重试/错误分类。父截止/取消仍保持RUN_DEADLINE/JobCancelled，不覆盖先前停止原因。
- 超时/取消只让调用方停止等待，不强杀worker、不提前归还容量；真实future结束后回调仅回收预算内计数和槽位。已结束Run阻断迟到I/O结果交付。OAuth请求/JSON解析在worker内，token只在调用方通过检查后安装，无迟到token写入。
- RunBudget增加llm_in_flight和固定scope=bound_sync_client_operations；journal严格投影非负整数/scope/固定停止类别，无schema。终态保存当时在途快照，不被完成回调回写成“现在服务端已经结束”，不等于实际计费/成功请求。原来的model_calls及transport计数归属保持。
- 同步JSON以既有DEPENDENCY_DOWN/503附reason_code与may_still_run，两个SSE与jobs展示固定错误和布尔，不发done；jobs审计503。仅新增两类等待停止使用白名单投影，原provider异常文本不外泄。未改模型/温度/tokens/thinking/Jev/排序/配额/重试次数，5处SDK及requests调用参数AST与修前一致。

## 验证与保留失败

修前3项均真实失败（5.74秒）：SDK忽略native timeout仍阻塞调用方、无在途计数、取消等待到SDK返回。修前6源码/SHA与原3合同文件冻结。初始接线后3新项+loop15/16共100通过（16.90秒），仅1条既有utcnow弃用告警。

扩展33项31通过/2夹具失败（7.31秒）：停止计时器在SQLite初始化期间触发，SDK未开始，未构成预期的“已启动I/O仍在途”场景。改为进入SDK后触发停止，并使用受控父时钟，不改产品默认预算或放宽真实停止。随后相关130项中本轮**33新专项均通过**，总129通过/1失败。

这1失败是既有家庭用例：模型调用前的画像确认保存后检查触发父RUN_DEADLINE，用例耗时501.325秒，整次运行2016.08秒；异常延迟来源尚未定位，不能称本轮修复。未改源码、预算或断言的独立复查1通过（6.02秒）。失败/XML/耗时审计保留，不与重跑相加；合并看130个不同相关用例均有通过证据，累计候选含该用例通过，异常延迟根因仍未确认。

33新项覆盖5 SDK类、Baidu推理/OAuth、真实worker阻塞/父截止/取消、预算与身份传递、容量等真实完成才回收、native TimeoutError重试、无Run兼容、journal严格快照、错误白名单与JSON/两种SSE/jobs，以及正常隔离增强入口超时后不新增地图/对话、相同失败命令不重执行。测试finally释放Event并shutdown拥有的pool，没有留下测试阻塞线程。

actual-release累计**37个src/web源文件（19新增，含2离线evaluation模块），57模块1398项=1394通过、4跳过、0失败**，XML suite 399.805秒。旧1高德/3Jev真实可选项仍跳过，loop新增累计568项，不累加重跑。8类任务/39硬条件foundation通过，11次领域model admission、10次tool admission、65次合成transport请求，不称真实服务或用户收益；contract_passed=true但release_eligible=false，尚未接受管发布。工作区/候选37源SHA一致，原release目标SHA不变；未复制.env或生产数据，碳因子与其他未选dirty保持release。七类继承provider凭据存在标志均false，只记录布尔；所有新SDK/HTTP均合成，无真实provider或旧额度复用。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_llm_wait_loop17.py -q --tb=short --junitxml=.dev-run/architecture-loop17/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_llm_wait_loop17.py tests/test_model_admission_loop16.py tests/test_llm_transport_loop15.py -q --tb=short --junitxml=.dev-run/architecture-loop17/focused-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_model_admission_loop16.py::test_actual_energy_native_admission_is_once_and_replay_has_no_model_effect -q --tb=short --junitxml=.dev-run/architecture-loop17/energy-recheck.xml
.venv/Scripts/python.exe .dev-run/architecture-loop17/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop17/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop17/archive_evidence.py
```

证据：[结果](evidence/architecture-loop17/cycle17-result.json)、[累计XML](evidence/architecture-loop17/candidate-tests.xml)、[修前3反例](evidence/architecture-loop17/before-tests.xml)、[原3合同](evidence/architecture-loop17/baseline-contract-tests.py)、[首批100通过](evidence/architecture-loop17/first-tests.xml)、[2夹具失败](evidence/architecture-loop17/expanded-tests.xml)、[相关129通过/1异常延迟](evidence/architecture-loop17/focused-tests.xml)、[延迟审计](evidence/architecture-loop17/focused-duration-audit.json)、[未改代码复查](evidence/architecture-loop17/energy-recheck.xml)、[任务gate](evidence/architecture-loop17/task-gate-report.json)、[观测](evidence/architecture-loop17/candidate-observations.json)、[候选SHA](evidence/architecture-loop17/candidate-sources.json)、[diff](evidence/architecture-loop17/candidate.diff)、[请求参数AST](evidence/architecture-loop17/request-ast-check.json)、[修前SHA](evidence/architecture-loop17/before-sha256.json)、[模块集](evidence/architecture-loop17/test-modules.json)、[网络隔离](evidence/architecture-loop17/network-isolation.json)、[证据SHA](evidence/architecture-loop17/evidence-sha256.json)。6修前源码和最终验证测试/规范/CLI已归档。

修前命令描述冻结时实际执行，当前代码不应复现3失败。异步/localhost累计回归按正常受管批准；外部网络测试守卫保持，无自动审批拒绝或绕过。

## 部署、限制与下一步

**未部署/重启/迁移生产；真实provider请求0，未读/外发生产资料，旧4次额度未复用。** 实际release仍20261013-002655-93aa2b，greenagent.top/data-prod/8001/命名隧道/网络和重启限制保持。前端未改，不重复视觉验收。

仅六同步非流式推理及OAuth有本轮有限等待，stream创建/next/close与OpenAI async总等待留下一单元；现有合作守卫保持。线程不能强杀，挂起worker会继续占容量且可能影响进程退出。journal在途是终态快照，不能据0推断scope外的async/第三方/后台没有在运行；新JSON语义明确scope。先前业务副作用不回滚，未知延迟的家庭模型前确认/旧auth偶发超时仍未修。

跨库恢复/保留、有限revise、完整版本产物、其他领域、20题先审、真实provider/独立质量/RAG/可选引擎和自然人实测仍待；foundation通过不等于release可发布，11项未整体完成，心跳ACTIVE。回退只恢复本轮实际变更的5个冻结既有源码并移除新helper接线（provider_runtime只冻结未修改），保留其他dirty及全部Run/用户数据；无线上变更，无需线上回退。后续发布仍需完整受管门禁、限定SHA、备份及回退。
