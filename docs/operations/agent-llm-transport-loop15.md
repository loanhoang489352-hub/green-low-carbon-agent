# Loop第十五轮：模型传输重试、流式与异步边界

2026-11-01，承接UTC07:21心跳；08:07/08:12接续合并到当前工作，没有启动重叠执行器。先读长期记忆/loop/架构审查/台账及实际release，再写[本轮设计](../design/agent-llm-transport-loop15.md)。**已实现、限定候选验证通过；未部署，A03及11项整体未完成。**

## 实际实现

- provider_runtime增加共同同步/异步调用前后guard、LLM transport尝试上下文及合作式异步暂停；保留wraps/协程签名，不二次扣已有model_calls。SDK/requests/httpx每次可见尝试检查同Run并收紧native timeout，重试等待不能越过父时限，停止不落mock或再次请求。
- 覆盖OpenAI/Zhipu/Ali/DeepSeek共用SDK、MiniMax独立重试、Baidu POST/OAuth，以及OpenAI.achat。OAuth原无timeout，补用已有LLM timeout上限，解析后通过检查才保存token。原模型、温度、tokens、thinking/effort、重试次数、路由/后验参数和SDK工厂max_retries=0保持；普通故障分类/回退兼容。
- SDK stream的创建每次计一次transport；取chunk前后/交付前检查父Run，中断不调用非流式补请求。创建后即取消、消费中断及正常EOF都关闭已有stream；未完成/空流不再记success=true，固定标为interrupted/empty。Mock分片也有停止检查。没有输出隐藏思维链或人为延长等待。
- Bayesian的停止异常直接传播，不记成模型失败更新观测；未改变选模算法。chat/mock/路由与解析后最终返回均受共同guard，内部回退不能清除预算停止。
- 独立llm_transport_attempts/scope=configured_client_hooks_including_auth进入严格journal投影，原旅行provider_attempts/scope不改；计数含OAuth，是客户端可见admission，非实际计费或隐藏SDK出站数。无新数据库schema。
- 拥有Run的asyncio Task.cancel原记failed，现保留CancelledError、记cancelled并锁存CANCELLED；可信Event可set时唤醒等待线程。已发生的副作用不回滚，不把取消包装成提供商错误。

## 验证与保留失败

初始7项修前均失败：同步/流式/mock的5项是真实缺口，异步2项因测试网络守卫误拒Windows asyncio内部socketpair。守卫改为只容许回环；受限重跑在事件循环初始化等待，已中断**本次测试进程**，未动服务。正常获准回环复查后**7个真实合同反例全部失败（0.59秒）**，才开始实现。无自动审批拒绝或绕过外部网络限制，过程记录保留。

修后初始7项及旅行33项合计40通过（7.66秒）。扩展104项102通过/2旧断言失败（42.34秒）：鉴权错误原release已带分类前缀和详情，mock正文原release不保证含“mock”字样。冻结actual-release源码复现同2失败（4.67秒）；旧测试改为分类前缀/空错误内容/不重试，及model=mock/非空内容/SDK未调用，没有改产品输出。随后相关146通过（28.77秒）。原生任务取消专项另留修前1失败（2.12秒），证实资源关闭但Run误记failed；修正后通过。

最终本轮新增**48项**：6类客户端的重试/参数/配额停止/无Run兼容、Baidu POST及OAuth、SDK流正常/迟到创建/迟到chunk/消费关闭与指标、异步迟到/退避取消/原生Task取消、路由不记假失败、mock停止、journal计数白名单、正常增强入口真实方法链路及命令重放/取消。相关107项（48新增+59个既有LLM合同）通过（37.33秒），取消唤醒与旧Run/预算24项通过（10.39秒）；重跑不累加。

actual-release累计**35个src/web源文件、17个新增文件**（含2个离线evaluation模块），**55模块1316项=1312通过、4跳过、0失败，pytest摘要371.53秒**（XML suite371.338秒）；75条既有utcnow弃用告警，跳过仍为旧1高德/3Jev真实可选项。59个既有LLM合同首次纳入组合，不算本轮新测例；loop新增累计**486项**。8类任务/39硬条件foundation gate通过，11次领域model admission、10次tool admission、65次合成transport请求；这些受控数据不等于全部调用成本、语义质量或用户效果，contract_passed=true而release_eligible=false。

实际增强入口通过受控SDK生成结构候选：正常轮次model_calls=1/llm_transport_attempts=1，旅行HTTP独立计数与控制transport一致，journal保留；相同命令重放不再调用SDK。SDK返回后取消则无新proposal/对话保存，Run/journal为cancelled。此前循环的其他dirty因子/碳模块未带入。源码、工作区、候选35项目标SHA一致，原release目标SHA不变。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_llm_transport_loop15.py -q --junitxml=.dev-run/architecture-loop15/before-corrected-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_llm_transport_loop15.py tests/test_llm_contract.py tests/test_llm_reliability.py tests/test_p6g_llm_mock.py tests/test_p6i_async_llm.py -q --junitxml=.dev-run/architecture-loop15/final-qualified.xml
.venv/Scripts/python.exe .dev-run/architecture-loop15/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop15/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop15/archive_evidence.py
```

修前命令只描述冻结反例，当前代码不应重现7失败。证据：[结果](evidence/architecture-loop15/cycle15-result.json)、[最终XML](evidence/architecture-loop15/candidate-tests.xml)、[修前反例](evidence/architecture-loop15/before-corrected-tests.xml)、[回环过程](evidence/architecture-loop15/permission-attempt.json)、[旧release断言基线](evidence/architecture-loop15/legacy-baseline.xml)、[基线SHA](evidence/architecture-loop15/legacy-baseline-sources.json)、[原生取消反例](evidence/architecture-loop15/native-cancel-before.xml)、[相关回归](evidence/architecture-loop15/final-qualified.xml)、[取消复查](evidence/architecture-loop15/cancel-qualified.xml)、[gate](evidence/architecture-loop15/task-gate-report.json)、[观测](evidence/architecture-loop15/candidate-observations.json)、[源码SHA](evidence/architecture-loop15/candidate-sources.json)、[diff](evidence/architecture-loop15/candidate.diff)、[模块集](evidence/architecture-loop15/test-modules.json)、[修前SHA](evidence/architecture-loop15/before-sha256.json)、[证据SHA](evidence/architecture-loop15/evidence-sha256.json)。7个修前文件（5源码/2旧测试）及中间失败/回归XML保留。

## 部署、限制与下一步

**未部署、重启或迁移生产，真实provider请求0，未读/外发生产用户资料，旧4次额度未复用。** 所有新SDK/requests/httpx均受控；旧合同用mock，继承的7类提供商凭据环境标志均为false，只记录是否存在，未输出凭据内容。greenagent.top/data-prod/8001、实际release/隧道/网络及重启次数限制保持。工作区LLM客户端修前与release同SHA，精确加这一文件，其他dirty工作不整包上线。前端未改，不重复视觉验收；旧auth偶发超时仍不宣称已修。

这不是所有逻辑模型调用统一计数：understanding/Jev/画像等如果绕过既有admit_model，本轮虽能在这些客户端观察transport并约束时限，逻辑配额归属仍待统一；第三方transport和未绑定Run的独立/后台调用也不自动纳入。原生socket/httpx超时不是总响应体硬墙钟，阻塞SDK/next不能强杀，有限等待/仍在途报告待完善。跨库恢复/保留、有限revise、真实provider/独立审阅/RAG/可选引擎及完整受管发布门禁未完成；自然人实测与20题先审保持。

下一单元统一领域/客户端/路由别名的逻辑模型admission，避免重复计数或内层清零，并推进等待边界；再有限修订及完整验收/限定发布。心跳ACTIVE，11项未全部完成。回退恢复本轮冻结源码即可，预算JSON扩展旧读兼容，不删Run/用户数据，不覆盖其他dirty工作，当前无需线上回退。
