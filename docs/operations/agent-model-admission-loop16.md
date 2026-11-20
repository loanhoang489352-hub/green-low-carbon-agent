# Loop第十六轮：逻辑模型调用归属与终态保护

2026-11-01，承接UTC08:17心跳。先读长期记忆/loop合同/架构审查/台账与实际release，再按[本轮设计](../design/agent-model-admission-loop16.md)实施。**已实现、专项及累计限定候选验证通过；未部署，A03及11项整体未完成。**

## 实际实现

- 新agent.model_admission提供有界单次预留。预留绑定预算对象、active/consumed和锁，原生入口最多消费一次；退出/异常/取消即失效，复制ContextVar不会再获得免费请求。未使用admission不退还，计数不是计费或成功推理数。显式不同预算/跨Run独立预留拒绝，不能清零父配额；无Run兼容保持。
- 城市候选、家庭reasoner和BudgetedLLM迁入reserve，原生共同SDK、MiniMax/Baidu、OpenAI.achat及SDK流创建接native逻辑请求。路由/别名/SDK重试/流chunk不重复扣数；空流后的同步请求是第二次实际推理，须再次入预算。OAuth仍只计transport。独立显式嵌套reserve视为独立admission，旧admit_model不授予“下一次免费”隐式状态。
- RunContext的检查保持首次quota/deadline/cancel优先，随后拒绝终态；旧model/tool admission也先检查。复制已结束Run不能启动SDK、工具admission或state保存，不更改原终态/消息。底层journal终结和summary仍可用。
- budget增加固定model_call_scope=domain_reservations_and_configured_native_entries；journal仅在合法整数model_calls和固定scope均存在时投影。旧仅计数输入原样兼容，无schema。配额上限、模型、温度/tokens、重试次数、Jev/排序均未改；原来绕过配额的请求现在可能更早耗尽。
- 原生client与修前AST对照，去掉本轮新增admission上下文/import后完全一致，核对重试/参数/回退逻辑未变。provider_runtime本轮冻结但未修改；其他dirty工作保持。

## 已执行验证与失败记录

修前12项全部真实失败（3.465秒）：6同步provider、async、stream共8项绕过父model配额0；4种done/partial/failed/conflicted复制上下文仍可调用SDK。冻结8文件及SHA，保留原XML；扩展测试后另提取原12个合同定义供复核，不将提取文件声称为修前原始字节快照。

接线后初始12项及loop15共60项通过（8.06秒）。扩展46项42通过/4夹具失败（14.73秒）：两个受控client误返回SDK形状而非有content的LLMResponse，两个导入写成不存在的dialogue_state；仅修测试夹具。最终49项新增及48项loop15共**97通过**（21.15秒），1条既有utcnow弃用告警。覆盖单次预留/重试、第二请求、空流回退、同步/异步并发、复制/失效、异常/取消/新Run、独立代理、预算身份、终态state及旧admission拒绝、scope白名单、惰性导入和正常家庭SDK/命令重放。

家庭增强入口经正常隔离schema与实际客户端方法：一次SDK请求与model_calls=1/transport=1一致，journal保留scope；相同命令不再调SDK/新增计划或报告。loop15已有实际旅行SDK/重放/取消合同保持通过。所有新SDK/requests/httpx均合成，7类继承provider凭据仅记录存在标志，全部false；未追加真实provider或外发生产资料。

累计actual-release候选：**36个src/web源文件白名单、18个新增文件**（含2离线evaluation模块），**56模块1365项=1361通过、4跳过、0失败，pytest摘要384.59秒**（XML suite384.461秒）；76条既有utcnow弃用告警，旧1高德/3Jev可选真实项仍跳过。loop新增累计535项，不累加重跑。8类任务/39硬条件foundation通过，11次model admission、10次tool admission、65次合成transport请求；这些不等于真实服务或自然人收益，contract_passed=true但release_eligible=false。未复制.env或生产data；release碳因子保持，工作区其他dirty因子/碳模块不带入。工作区/候选36源文件SHA匹配，原release36目标SHA不变；无生产迁移/发布/重启。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_model_admission_loop16.py -q --junitxml=.dev-run/architecture-loop16/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_model_admission_loop16.py tests/test_llm_transport_loop15.py -q --tb=short --junitxml=.dev-run/architecture-loop16/focused-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop16/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop16/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop16/archive_evidence.py
```

证据：[结果](evidence/architecture-loop16/cycle16-result.json)、[累计XML](evidence/architecture-loop16/candidate-tests.xml)、[修前反例](evidence/architecture-loop16/before-tests.xml)、[原12合同提取](evidence/architecture-loop16/baseline-contract-tests.py)、[首批60通过](evidence/architecture-loop16/first-tests.xml)、[4夹具失败](evidence/architecture-loop16/expanded-tests.xml)、[专项97通过](evidence/architecture-loop16/focused-tests.xml)、[任务gate](evidence/architecture-loop16/task-gate-report.json)、[观测](evidence/architecture-loop16/candidate-observations.json)、[候选SHA](evidence/architecture-loop16/candidate-sources.json)、[diff](evidence/architecture-loop16/candidate.diff)、[模型AST](evidence/architecture-loop16/client-ast-check.json)、[修前SHA](evidence/architecture-loop16/before-sha256.json)、[模块集](evidence/architecture-loop16/test-modules.json)、[网络隔离](evidence/architecture-loop16/network-isolation.json)、[证据SHA](evidence/architecture-loop16/evidence-sha256.json)。修前8文件和最终验证测试/规范/CLI均归档。

首条仅描述实际修前执行，当前代码不应复现12失败。Windows asyncio/localhost按正常受管批准测试，网络守卫只允内部回环或全拒外网，无自动审批拒绝或绕过。

## 部署、限制与下一步

**未部署/重启/迁移生产；真实provider请求0，旧4次额度未复用。** 实际release仍20261013-002655-93aa2b，greenagent.top/data-prod/8001/命名隧道/网络及既定重启次数保持。未改前端，不重复视觉验收；旧auth偶发超时不宣称已修。

还不覆盖绕开这些入口的第三方transport、无Run后台及全部独立Graph分支；这些需要明确归属。原生SDK/socket/next不是总响应体硬时限，阻塞有限等待及仍在途报告是下一工作单元。先前副作用不回滚，跨库恢复/保留、有限revise、完整版本产物、真实provider/独立质量/RAG/可选引擎/20题先审/自然人实测仍待。foundation通过不等于release可发布，11项不标整体完成，心跳ACTIVE。

回退只恢复本轮冻结6个实际改动的既有源码及旧测试/移除新helper接线，不覆盖其他dirty，不删Run/用户数据；预算JSON扩展兼容旧读。无线上变更，无需线上回退。后续限定发布仍须受管完整门禁、SHA、备份/回退及重启限制。
