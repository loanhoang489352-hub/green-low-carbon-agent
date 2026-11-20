# 工具等待与持久化取消：loop36 实现与验证

2026-11-03，Asia/Shanghai。**局部已设计、已实现、隔离候选验证完成；未独立审阅、未部署，11项未完成。** [设计](../design/agent-durable-wait-cancellation-loop36.md)、[结果](evidence/architecture-loop36/cycle36-result.json)、[证据SHA](evidence/architecture-loop36/evidence-sha256.json)。

## 实际改动与范围

BoundedToolRuntime存在当前Run时，原合法输入检查后、占槽前checkpoint；复制原ContextVar到同工具线程，原期限内最多50ms等待切片之间及完成/异常/超时返回前核同Run。持久化意图、父deadline、本地Event和坏journal能退出等待，迟到结果/异常不得替代停止。无Run保原单次future.result路径；native TimeoutError保原TOOL_TIMEOUT，不重执行或自动重试。future在切片超时后恰好完成时读取已完成结果/异常，不误报整个工具超时。

只有真实future完成的原done_callback释放槽。调用方取消/超时不future.cancel、不提前归还、不谎称底层SDK已死；新的Run在旧worker仍在时收到TOOL_CAPACITY，真实退出后可使用槽。既有取消HTTP requested/ack与underlying_calls_stopped=null/已存产物不回滚合同保持，没有新工具in_flight统计。

同步provider_pause仅对绑定journal的Run分段原间隔，保budget.clock/父deadline、原显式外部Event和无wait时sleep语义；无journal旧Event一次等待不变。LLM sync/stream/async已有checkpoint循环本已读取持久化意图，本轮只增加其受控客户端实效验证，没有重复实现。50ms仅检查切片，不保证生产取消延迟；SQLite原2秒timeout/调度/存储压力另计。直接socket/全部可选引擎/完整恢复或跨库原子性仍未完成。

## 失败与验证

- 原2反例均失败：持久化取消后工具调用方/同步退避仍在原阻塞期间等待；初2实现通过，保XML及两产品冻结来源。
- 首22项在21个进度点后async用例未退出，Ctrl-C结束，无最终XML，不计通过；保存中断JSON。正常工具批准后的30秒总上限/8秒faulthandler诊断1过、60秒上限完整22过，日志/XML/进程结果保留。首次无栈，不能仅由权限差异断言确切根因，原A11旧浏览器鉴权超时也未宣称解决。
- root差异复核发现完成竞争窗口；冻结2产品/测试及首候选manifest，主动结束尚未完成的首2114项累计回归，不计通过。两确定性Future反例（成功/ValueError）均真失败，修成只读取已完成future的真实outcome后通过，无重新提交工具。最终**24项专项通过，XML 3.068秒**。
- 专项覆盖独立连接意图/真实lease、占槽前取消、工具仍阻塞时调用方停止、取消/父deadline/坏意图、完成边界成功/异常/TimeoutError、槽保留及新Run恢复、旧native超时与unbound路径、虚拟clock的原总退避/零等待/外部Event/sleep分支。线程全部finally释放/join；生产数据库和网络拒绝守卫。
- 正常城市增强入口在合成地点HTTP暂停期间，持久化停止后调用方先结束，Run/command cancelled，无新观测/final/STM；旧transport真实释放后仍无迟到写入，原1模型/1地点受控请求不重做。真实配置客户端sync/stream/async合成transport同样观察DB意图，无新增模型重试；async只有Windows自身socketpair可连接，HTTP全受控，0外部真实provider。
- `.venv/Scripts/python.exe .dev-run/architecture-loop36/run_candidate.py`：actual-release明确**65源（36新增含2evaluation）/76模块，2116项=2112通过4跳过、99次既有utcnow警告**，XML 328.767秒。293项相关从最终XML提取，不另跑/重复相加；24新，loop新累计1286。8类39基础合同过，11模型/10工具admission、65受控传输仅门禁计数，**release_eligible=false**。
- 两冻结源对上loop35，其余63累计源SHA保持；tool_runtime除execute/provider_runtime除同步pause外AST不变，RunBudget/worker槽回调/其他provider函数保持。65目标/harness/spec/test与release指纹核对，dirty政策/因子/KB不混入。root测试/人工diff不当独立审阅，无新浏览器布局或真实provider验收。

累计运行曾触发30秒faulthandler诊断，栈停在基础任务source_binding的文件读取，随后该模块9项继续通过；保存输出摘录，不称测试失败/硬超时，也不从单栈推断生产延迟根因。

证据：[修前2失败](evidence/architecture-loop36/baseline-tests.xml)、[竞争2失败](evidence/architecture-loop36/completion-race-counterexample.xml)、[最终专项](evidence/architecture-loop36/final-focused-tests.xml)、[累计](evidence/architecture-loop36/candidate-tests.xml)、[相关](evidence/architecture-loop36/related-from-candidate.xml)、[兼容](evidence/architecture-loop36/compatibility-check.json)、[门禁](evidence/architecture-loop36/task-gate-report.json)、[限定源](evidence/architecture-loop36/candidate-sources.json)。本轮不因用例多声称独立任务质量、推荐收益、地图或所有SDK取消完成。

## 部署、回退与待办

无生产迁移/发布/重启/配置/域名/隧道网络变更；实际release/data-prod/8001保持。回退本轮2来源，不删除取消表/意图或用户记录，回退后等待退回原检查边界。已有提交产物不回滚，没有工具强杀/所有等待即时感知或跨库事务。

地图仍等待此前请求的安全登录控制台上下文；未重试或切通道绕过URL安全中断，未新验SDK，仍未恢复上线。[地图中断](map-dynamic-restoration-interruption-2026-11-03.md)。旧4次模型额度未复用；检索/Jev20题先审和真实测量依赖保留。下一步可独立处理A03恢复/保留/交付或A11旧鉴权异常/质量门禁，安全控制台就绪后优先地图；11项与automation ACTIVE。
