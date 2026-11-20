# Loop第十八轮：SDK流式资源的有界等待

2026-11-01，承接UTC09:45心跳。先读长期记忆/loop合同/架构审查/台账及实际release，按[本轮设计](../design/agent-stream-wait-loop18.md)实施。**已实现、新专项/相关及累计限定候选验证通过；未部署，A03及11项整体未完成。**

## 实际实现

- llm_wait抽出submit/ticket与共同有限信号等待，非流式execute维持原合同；新增agent.llm_stream，一个worker拥有SDK stream创建、iter、next、close完整生命周期。与同步请求共享现有独立4槽位，不另开无限线程/队列；请求与响应单项，按消费者拉取，不预取。
- caller等待create/iter/每次next/正常close，取既有native timeout与父剩余；等待超时锁存LLM_WAIT_TIMEOUT，父截止/取消保留首因，停止不走同步补请求。早于等待上限返回的native create错误仍原重试，普通流故障仍原回退，真实第二请求另扣admission。模型/参数/Jev/排序/默认配额/重试次数不变，5处SDK/requests调用参数AST一致。
- 超时/取消/consumer close只发送abandon和唤醒，主线程不跨线程close。worker从挂起调用返回后检查停止，迟到资源/片段不交付，串行close恰一次；容量一直等真实worker退出（包括close）才归还。已停止/中断的合作清理最多50ms，不能等待整个挂起SDK才响应停止；未退出继续显示在途。
- 保留loop17的llm_in_flight/sync scope，单独新增llm_streams_in_flight及bound_sdk_stream_lifecycles，覆盖创建/打开空闲/取段/关闭资源。journal严格投影计数/scope，无schema；终态快照不因晚到回调改写。RuntimeLimit.may_still_run综合两类占用，既有JSON/SSE/jobs安全错误投影复用，不外泄provider原文。
- 绑定资源拒其他Run消费；owner结束后worker清理空闲流，不多读下一段。无Run保持旧native流行为；普通close异常沿用软清理，回收本地lease不证明远端生成/计费停止。正常完整非空EOF才记success，中断/close等待超时记interrupted。

## 已执行验证

修前3个真实反例全失败（3.75秒）：create、next、close忽略timeout后仍阻塞caller。冻结4既有源码及SHA与原3合同。接线后首批133项通过（17.64秒）：3初始新项及loop15/16/17原130项，1条既有utcnow弃用告警；扩展本轮29项全部通过（2.79秒），无新增修后失败，不累计重跑。

29项覆盖5配置SDK stream类的单次模型/transport及参数保留，create/iter/next/close真实阻塞，迟到创建/段不交付和串行恰一次close，无并发close/预取，容量等真实结束才回收并恢复新Run，父取消/deadline首因，consumer close和EOF清理阻塞不假报成功，native create重试/普通故障第二请求回退、跨Run拒绝/owner结束清理空闲流、无Run兼容、并发pull拒绝及journal严格快照。所有Event在finally释放，拥有的pool会shutdown，无遗留测试阻塞。

actual-release限定候选**38源文件（20新增，含2离线evaluation模块）/58模块1427项=1423通过、4跳过、0失败**，XML suite 379.508秒；旧1高德/3Jev真实可选项仍跳过，loop新增累计597项，不累计重跑。8类任务/39硬条件foundation通过，11次领域model admission、10次tool admission、65次合成transport请求，不推导为真实服务或自然人收益；contract_passed=true但release_eligible=false，未接受管发布。工作区/候选38源SHA匹配，原release38目标SHA不变。无.env/生产数据复制，碳因子与未选dirty保持release；继承的7类provider凭据只记录存在布尔，均false，所有新SDK/HTTP均合成。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_stream_wait_loop18.py -q --tb=short --junitxml=.dev-run/architecture-loop18/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_stream_wait_loop18.py tests/test_llm_transport_loop15.py tests/test_model_admission_loop16.py tests/test_llm_wait_loop17.py -q --tb=short --junitxml=.dev-run/architecture-loop18/first-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_stream_wait_loop18.py -q --tb=short --junitxml=.dev-run/architecture-loop18/expanded-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop18/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop18/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop18/archive_evidence.py
```

证据：[结果](evidence/architecture-loop18/cycle18-result.json)、[累计XML](evidence/architecture-loop18/candidate-tests.xml)、[修前3反例](evidence/architecture-loop18/before-tests.xml)、[原3合同](evidence/architecture-loop18/baseline-contract-tests.py)、[首批133通过](evidence/architecture-loop18/first-tests.xml)、[29专项](evidence/architecture-loop18/expanded-tests.xml)、[任务gate](evidence/architecture-loop18/task-gate-report.json)、[观测](evidence/architecture-loop18/candidate-observations.json)、[候选SHA](evidence/architecture-loop18/candidate-sources.json)、[diff](evidence/architecture-loop18/candidate.diff)、[请求参数AST](evidence/architecture-loop18/request-ast-check.json)、[修前SHA](evidence/architecture-loop18/before-sha256.json)、[模块集](evidence/architecture-loop18/test-modules.json)、[网络隔离](evidence/architecture-loop18/network-isolation.json)、[证据SHA](evidence/architecture-loop18/evidence-sha256.json)。4修前源码和最终测试/规范/CLI均已归档。

首条描述实际修前执行，当前代码不应再现3失败。异步/localhost累计回归按正常受管批准；外网守卫保持，未发生自动审批拒绝或绕过。

## 部署与剩余边界

**未部署/重启/迁移生产；未读或外发生产资料，真实provider请求0，旧4次额度未复用。** release仍20261013-002655-93aa2b，greenagent.top/data-prod/8001/命名隧道/网络/既定重启限制保持，前端未改，不重复视觉验收。

绑定SDK流才受本轮资源合同约束，无Run legacy入口、第三方和独立后台未自动接管；stream计数含空闲打开资源，不能据其他计数0推断没有运行。线程不能强杀，挂起next/close仍占容量且可能阻挡进程退出。OpenAI async总等待及Task资源归属下一单元继续；跨库/恢复/保留/有限revise/完整产物/其他领域、独立质量/真实provider/RAG/可选引擎、20题先审和自然人实测仍待。旧auth超时、家庭模型前异常延迟未定位，不因本轮通过称已修。

回退只恢复本轮4冻结既有源码及移除新helper接线，不覆盖其他dirty，不删Run/用户数据；JSON扩展旧读兼容，无线上变更无需线上回退。后续发布仍须完整受管门禁、限定SHA、备份/回退，foundation通过不等于release可发布。心跳ACTIVE，11项均未整体完成。
