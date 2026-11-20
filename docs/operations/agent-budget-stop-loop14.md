# Loop第十四轮：预算停止与旅行HTTP边界

2026-11-01，承接UTC06:56心跳，同目标接续没有重叠执行器。先读PROJECT_MEMORY/loop/架构审查/逐项台账及实际release，再写[停止与HTTP边界设计](../design/agent-budget-stop-loop14.md)。**已实现，专项与限定候选组合验证通过；未部署，A03整体未完成。**

## 实际改动

- RunBudget用私有锁保护检查/计数，首次观察到模型配额/工具配额/时限/取消后记录固定停止类别；后续检查、模型/工具/HTTP admission继续停止，回退、清除Event或改上限/时钟不能恢复本Run。最后一次合法调用仍可完成，新Run独立。默认120秒/7模型/8工具及既有子配额不变。
- ItineraryHandler候选和地图两处显式传播RuntimeLimit/scope/journal停止；普通可选服务异常仍有原安全回退。即使模型内部吞掉配额异常并返回合法候选，后续checkpoint也阻断地图、proposal和STM新提交。
- 新agent.provider_runtime不接收URL/身份/请求正文，提供HTTP尝试前后检查、父剩余超时及可取消暂停。导航的地理编码/路径/重试、天气一或两次HTTP，以及日程有界worker的HTTP都接同Run；实际原生timeout取原上限和父剩余的较小值，不改原重试次数/间隔、评分或地图。
- 日程继续45秒/24HTTP子预算、QPS退避与partial；父停止不再一律转_StopBatch。局部TOOL_TIMEOUT/TOOL_CAPACITY仍映射原部分结果，不能伪称父模型/工具配额耗尽。
- 新provider_attempts是已接线旅行HTTP admission，provider_attempt_scope固定travel_http_hooks。RunJournal白名单保存非负计数、固定scope/stop_code，不存URL/密钥/异常/载荷；旧记录兼容、无新schema。旧not_all_provider instrumentation标签不冒称全部成本。

## 修前反例与验收

修前首组6失败/1通过（8.08秒）：其中4个纯预算反例真实复现，2个增强测例误在已有Run内提交带编号命令，被既有嵌套命令保护挡住。修测试为在正常外层创建Run时注入零预算，未改运行代码；修前复查仍**6失败/1通过（10.16秒）**，两处真实城市日程均将配额异常吞成回退并继续返回。两份XML保留，不把夹具错误算产品缺陷。

修复后预算/既有Run、共同阶段与journal组合68通过（13.95秒）；预算/HTTP/导航/日程组合106通过（21.68秒）。补模型内部吞异常与journal非法stop后，新增共**41项**（停止8项、HTTP/投影33项）；工作区相关120项=119通过/1旧因子断言失败（40.46秒）。该旧例期待公交上界0.648，工作区未发布全国因子给0.5177；actual release加仅既有dirty因子及碳模块、不含本轮预算改动的隔离基线重现同一失败（7.97秒）。基线首轮缺PYTHONPATH收集错误（1.13秒）也保留；修路径后才取得反例。没有更改旧断言、因子或碳模块迎合测试。

基于实际release历史因子的34源文件候选，41新专项、既有路线真实性/导航/日程共**118通过（63.86秒）**。新增覆盖：异常被吞后的永久停止、真实增强命令失败而非保存回退、最后合法调用/新Run独立、HTTP每次重试原生超时收紧、返回/异常/等待时取消、迟到时限、无Run兼容、天气、真实工具6个HTTP阶段、日程线程/QPS/迟到响应/局部限制、并发admission、journal计数/固定字段/非法stop、独立进程无agent/数据初始化。所有HTTP响应受控，未请求真实provider。

最终actual-release候选**34个src/web源文件、17个新增源文件**（其中2个为离线evaluation模块），**50模块1209项=1205通过、4跳过、0失败，pytest摘要169.55秒**（XML suite167.809秒）；75条既有utcnow弃用告警，4跳过仍旧1高德/3Jev真实可选项。41新增使loop专项累计**438项**，不重复计重跑。8类任务/39硬条件foundation gate通过；11次model admission、10次tool admission、65次合成transport请求，仅是已接线范围。contract_passed=true、release_eligible=false，仍不放行受管发布；没有把测试时长当真实规划耗时或质量/减排收益。

证据：[结果](evidence/architecture-loop14/cycle14-result.json)、[最终XML](evidence/architecture-loop14/candidate-tests.xml)、[候选专项](evidence/architecture-loop14/candidate-qualified.xml)、[修前真实反例](evidence/architecture-loop14/before-corrected-tests.xml)、[工作区因子失败](evidence/architecture-loop14/http-qualified.xml)、[无本轮代码的因子基线](evidence/architecture-loop14/dirty-factor-baseline.xml)、[基线指纹](evidence/architecture-loop14/dirty-factor-baseline-sources.json)、[gate](evidence/architecture-loop14/task-gate-report.json)、[观测](evidence/architecture-loop14/candidate-observations.json)、[源码SHA](evidence/architecture-loop14/candidate-sources.json)、[diff](evidence/architecture-loop14/candidate.diff)、[模块集](evidence/architecture-loop14/test-modules.json)、[修前SHA](evidence/architecture-loop14/before-sha256.json)、[证据SHA](evidence/architecture-loop14/evidence-sha256.json)。两份修前XML、初始夹具/路径错误、各次相关回归及6个修前源码均已保留。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_budget_stop_loop14.py -q --junitxml=.dev-run/architecture-loop14/before-corrected-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_budget_stop_loop14.py tests/test_travel_http_budget_loop14.py tests/test_travel_truthfulness.py tests/test_itinerary_journey_20261029.py tests/test_domain_handler_loop7.py tests/test_run_journal_loop5.py -q --junitxml=.dev-run/architecture-loop14/http-qualified.xml
.venv/Scripts/python.exe .dev-run/architecture-loop14/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop14/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop14/archive_evidence.py
```

修前命令仅用于冻结反例，当前代码不应再产生同样6失败；before源文件和SHA保留，不自动覆盖工作区复现旧行为。

## 部署与剩余边界

**未部署/重启/迁移生产，未请求真实模型/地图、未外发生产资料，旧4次额度未复用。** greenagent.top、data-prod、8001、实际release/隧道/网络保持。候选仅在loop13白名单上加provider_runtime与已核对release一致的extended.py，其他dirty源码/config/因子/KB未整包带入；2个离线evaluation模块仍需与未来运行发布清单区分。前端未改，不重复视觉验收，也不据此称旧auth偶发超时已修复。

provider_attempts尚不覆盖所有模型client/SDK重试、Jev/router/异步/流式或后台Wiki，也不是计费次数；全局HTTP次数配额未新增。urllib原生timeout为socket操作边界，不是总响应体硬墙钟；慢速在途响应仍可能等到下一合作检查，不能称底层HTTP/SDK已经被杀死。日程BoundedToolRuntime仅停止等待，原有容量守卫保留；先前事实/计划/文件不回滚，跨库协调/恢复/保留仍待。

下一单元继续LLM client原生超时/重试共同边界及逻辑调用计数归属，再有限observe/revise和完整受管门禁/阶段发布。模型/参数/排序与20题先审、自然人实测边界保持；心跳ACTIVE，11项未全部完成。

回退仅恢复本轮冻结源文件并撤下新helper接线，保留旧新Run/日志/数据，不做逆迁移或覆盖其他dirty工作。当前无需线上回退；正式发布继续受管测试/SHA/备份与回退及既定重启次数限制。
