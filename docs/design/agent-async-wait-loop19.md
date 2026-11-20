# 第十九轮：OpenAI异步总等待与Task资源归属

2026-11-01，承接loop18/A03。先读长期记忆/loop/架构审查/台账及实际release，仍20261013-002655-93aa2b。只本地实施/合成验证，无生产迁移/发布/重启/资料外发，不追加真实provider/复用旧4次额度，固定域名/data-prod/8001/隧道/网络和重启限制保持。

## 依据与方案

同步与SDK stream caller已有限等待，但OpenAI.achat仍直接await httpx上下文，native timeout不保证包含enter/exit，吞取消的清理可能无限等待。不能用wait_for把取消成功当成前提，也不能取消后无界await Task。采用有归属的独立Task，覆盖同一次客户端enter/post/解析/exit，caller以已有native timeout与父剩余取小等待，保留迟到Task的真实在途和容量。

- llm_wait抽出共享容量lease；既有同步/流式合同保持，新async Task也共用原4槽位，不另建无限队列/新并发参数。只绑定当前Run时启用；Task继承相同ContextVar/owner/cid/预算，模型admission仍一次，每次实际异步attempt仍计一次transport；普通错误返回前必须完成其context退出，原重试/退避/模型参数不改。
- 新agent.llm_async以asyncio.wait轮询已拥有的Task，不用会等待取消完成的wait_for。caller总等待覆盖enter/post/解析/exit，墙钟native上限与父剩余约束；等待超时锁存LLM_WAIT_TIMEOUT，容量满LLM_CAPACITY，父截止/取消保持首因，停止不落mock或再次请求。
- 首次caller停止后只发一次Task.cancel，最多一个既有轮询间隔50ms等待合作清理。吞取消或阻塞异步exit时Task仍被强引用、继续占slot，真正done后回调才回收计数/容量并读取异常防止未取回异常泄露。回调不更新任务、响应或终态journal，不把Task.cancel调用等同传输已中止。
- 原生owner Task.cancel必须保留CancelledError；helper先锁存/设置可信取消信号，再取消child，防清理窗口出现新I/O。checked_async_llm_call只在原生取消时保留该异常，不用finally检查替换成JobCancelled；其他停止/返回仍复查。httpx enter后和post后复查同Run，迟到enter不能新发POST，迟到结果不能解析后交付/写入业务。
- 保留旧sync/stream计数语义，另加llm_async_in_flight与固定scope=bound_openai_async_operations，覆盖Task全生命周期（含enter/exit）；RuntimeLimit.may_still_run综合三类占用。journal严格投影非负整数/固定scope，无schema；终态为当时快照，不由晚到回调改成伪实时状态。既有JSON/SSE/jobs固定错误合同复用，无原始provider异常外发。
- 无Run保持原await/取消行为，mock/缺client/缺httpx的同步回退不无端创建Task。阻塞事件循环的同步CPU/恶意原生调用不能被asyncio抢占；event loop/asyncio.run退出仍可能等待吞取消的任务，不能宣称整个进程总等待已经硬截断。原SDK/HTTP native timeout、默认配额、重试次数、模型/温度/tokens/Jev/排序不变。

## 验证与证据

冻结5源码/SHA；先留enter/post/exit忽略timeout、owner取消等待清理和在途缺失反例。合成asyncio.Event，finally释放所有被阻塞Task并在测试loop内排空，正常批准Windows内部回环，不访问外部服务/生产库。验证合作取消与吞取消、父deadline/Event取消/原生Task.cancel首因、late enter不POST/late结果不交付、清理前不归还容量与恢复、同owner/task/模型归属、异步异常已取回、正常/普通错误重试/无Run/mock/缺依赖回退、journal严格快照及既有合同。

actual-release承接38白名单加新helper，相关与累计回归及8类39合同foundation，SHA/diff/真实失败/修正归档；gate通过不等于release可发布，不称真实模型或自然人收益。

实施中已观察到旧loop16异步配额夹具依赖“首次I/O在同一个协程内联开始”的调度：新Task在实际运行前父预算已被第二分支停止，因而model admission=1但transport=0。停止后拒绝新I/O是本合同要求，不为满足旧假设提前发请求。冻结该旧测试，改为用Event明确等待首次I/O进入后再竞争第二admission，保留原严格次数与两分支停止断言；另外验证Task尚未开始就停止时确实没有POST。

## 回退与未完成

仅恢复5本轮实际变更源码及移除新helper接线，保留其他dirty和Run/用户数据；JSON扩展旧读兼容，无schema。无Run legacy/第三方/后台、事件循环/进程退出与不可抢占调用、跨库恢复/保留/有限revise/完整产物/其他领域、完整受管门禁、既有auth/家庭前置延迟、20题先审/真实provider/独立质量/自然人实测仍待。后续发布仍须限定候选/SHA/备份/回退和受管机制。
