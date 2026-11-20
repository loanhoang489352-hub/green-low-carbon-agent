# Loop第十九轮：异步Task总等待与取消归属

2026-11-01，承接UTC10:08心跳。先读长期记忆/loop/架构审查/台账与实际release，按[本轮设计](../design/agent-async-wait-loop19.md)实施。**已实现、新专项/配额复查及累计限定候选验证通过；未部署，A03及11项整体未完成。**

## 实际实现

- llm_wait抽出共享资源lease，原同步/流式submit保持合同；新agent.llm_async拥有单个Task，覆盖OpenAI异步attempt的AsyncClient进入、POST、解析与退出，共用既有4槽位。不新设模型/并发/重试参数，不另建无限队列；无Run保持原直接await。
- caller用asyncio.wait检查同Run的native墙钟上限和父剩余，不用会等待取消完成的wait_for。等待超时锁存LLM_WAIT_TIMEOUT，容量满LLM_CAPACITY，父截止/Event取消保持首因；真实native错误完成context退出后才按原策略重试，停止不落mock或新请求。
- 首次停止只发一次child.cancel，合作清理最多一个既有轮询间隔50ms。吞取消/迟到退出仍占slot并由受限强引用集合保活；真正done后回调读取异常、回收计数和容量，不写业务/终态journal。不将调用cancel等同底层传输已强杀。
- 原生owner Task.cancel先锁存取消与设置可信Event，checked_async守卫保留CancelledError；其他异常/返回仍复查。httpx enter后、post后复查，迟到enter不新发POST，迟到post不解析/交付结果，清理仍可退出context。
- 独立llm_async_in_flight及bound_openai_async_operations严格投影journal，旧sync/stream含义不变，无schema。RuntimeLimit.may_still_run综合三类本地占用，复用既有JSON/SSE/jobs安全错误。终态是当时快照，晚到回调不回写为伪实时状态；Task done/计数0不证明SDK连接、服务端生成或计费已停止。
- SDK/requests/httpx共6调用位置的参数AST与修前一致，模型、温度/tokens、native timeout、重试次数、Jev/排序/配额未改；mock/缺client不建Task，缺httpx保持同步回退且不双扣admission。

## 验证与真实失败

修前5项均真实失败（4.94秒）：enter/post/exit越过总等待、owner Task取消等异步清理完成、缺异步在途观测。5源码及原5合同冻结。首批164相关项163通过/1旧夹具失败（29.60秒），1条既有utcnow弃用告警。

旧loop16配额夹具假设首次I/O在调用协程内联启动。独立Task尚未运行时另一分支已耗尽配额，程序正确停止了首次I/O：model admission=1而transport=0。没有为满足旧假设先发请求、放宽配额或降低次数断言；先冻结旧测试，再用Event明确等待首次POST进入后竞争第二admission，保留原严格次数/两分支停止断言，并新验证Task启动前停止确实不发HTTP。25新专项及该旧2参数项共27通过（2.79秒），不累计重跑。

25新项覆盖enter/post/exit等待、合作与吞取消、parent Event/deadline/native Task.cancel、late enter不POST/late结果不解析交付、整个context同Task/同Run、退出前不归还容量并阻止同步/流式新调用、native错误退出后重试及参数、无Run/mock/缺依赖同步兼容、strict journal快照、未取回异常防泄漏、Task factory失败回收及提前停止。所有释放Event和Task排空都在测试loop内完成，不留测试挂起任务。

actual-release限定候选**39源文件（21新增，含2离线evaluation模块）/59模块1452项=1448通过、4跳过、0失败**，XML suite 382.980秒；旧1高德/3Jev真实可选项仍跳过，loop新增累计622项，不累计重跑。8类任务/39硬条件foundation通过，11次领域model admission、10次tool admission、65次合成transport请求，不推导真实服务或自然人收益；contract_passed=true但release_eligible=false，未接受管发布。工作区/候选39源SHA一致，原release39目标SHA不变。未复制.env或生产数据，碳因子及未选dirty保持release；继承7类provider凭据只记录存在布尔，均false；新SDK/httpx均合成。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_async_wait_loop19.py -q --tb=short --junitxml=.dev-run/architecture-loop19/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_async_wait_loop19.py tests/test_stream_wait_loop18.py tests/test_llm_wait_loop17.py tests/test_model_admission_loop16.py tests/test_llm_transport_loop15.py -q --tb=short --junitxml=.dev-run/architecture-loop19/first-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_async_wait_loop19.py tests/test_model_admission_loop16.py::test_async_children_share_reservation_at_most_once -q --tb=short --junitxml=.dev-run/architecture-loop19/expanded-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop19/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop19/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop19/archive_evidence.py
```

证据：[结果](evidence/architecture-loop19/cycle19-result.json)、[累计XML](evidence/architecture-loop19/candidate-tests.xml)、[修前5反例](evidence/architecture-loop19/before-tests.xml)、[原5合同](evidence/architecture-loop19/baseline-contract-tests.py)、[首批163通过/1调度夹具失败](evidence/architecture-loop19/first-tests.xml)、[25专项+2配额复查](evidence/architecture-loop19/expanded-tests.xml)、[任务gate](evidence/architecture-loop19/task-gate-report.json)、[观测](evidence/architecture-loop19/candidate-observations.json)、[候选SHA](evidence/architecture-loop19/candidate-sources.json)、[diff](evidence/architecture-loop19/candidate.diff)、[请求参数AST](evidence/architecture-loop19/request-ast-check.json)、[修前SHA](evidence/architecture-loop19/before-sha256.json)、[模块集](evidence/architecture-loop19/test-modules.json)、[网络隔离](evidence/architecture-loop19/network-isolation.json)、[证据SHA](evidence/architecture-loop19/evidence-sha256.json)。5修前源码、旧配额测试及最终测试/规范/CLI均归档。

首条描述修前实际执行，当前代码不应再现5失败。Windows asyncio/localhost按正常受管批准、外网守卫保持，无自动审批拒绝或绕过。

## 部署、限制与下一步

**未部署/重启/迁移生产，未读或外发生产资料，真实provider请求0，旧4次额度未复用。** release仍20261013-002655-93aa2b，greenagent.top/data-prod/8001/命名隧道/网络/既定重启限制保持。前端未改，不重复视觉验收。

有限等待需要事件循环能协作运行；同步CPU/native代码阻塞loop不能被抢占。吞取消的Task可能继续占容量，asyncio.run/loop/进程退出仍可能等待它，不冒称整进程已硬截止。无Run legacy/第三方/后台未自动接管；本地Task done不证明远端传输/生成/计费停止。旧auth与家庭模型前异常延迟未定位，不因本轮通过称已修。

下一单元推进有限领域修订与持久化恢复/保留，再完整受管门禁/限定发布；跨库/完整版本产物/其他领域、独立质量/真实provider/RAG/可选引擎、20题先审和自然人实测仍待。回退恢复5本轮实际修改源码及旧测试/移除新helper接线，不覆盖其他dirty、不删Run/用户数据；JSON旧读兼容，无线上变更无需线上回退。foundation通过不放行release，11项未整体完成，心跳ACTIVE。
