# 持久化停止请求在工具等待与同步重试间隔生效（loop36）

2026-11-03，承接loop35的65源候选与真实鉴权取消端口。本轮A03/A11选择已经有canonical取消意图和写入守卫、但仍缺等待感知的有限单元；不启动其他执行器，不重试被URL安全校验终止的地图UI。

## 依据与范围

src/agent/tool_runtime.py的BoundedToolRuntime.execute提交复制ContextVar的工具线程后一次future.result(timeout)，期间不检查RunContext；journey._Budget.request真实调用该入口。src/agent/provider_runtime.py的同步provider_pause一次Event.wait(seconds)，重试退避的DB意图不会自动设置进程内Event。LLM sync/stream/async的已有等待循环已每次调用context.checkpoint，loop34已使其读持久化意图，不另写平行轮询器。

只改这两个已有源，保原输入/工具名、worker数量、无队列admission、无自动重试、超时错误及provider次数/参数/退避总时长。先冻结并与loop35 SHA核对，保存原等待无法在外部意图后及时退出的两个反例；不调用生产数据或真实provider。

## 行为合同

BoundedToolRuntime在存在当前RunContext时，先checkpoint再尝试占槽/提交；在原等待期限内每个至多50ms的等待边界复核同一context（沿已有LLM循环间隔）。完成/异常/超时返回前也复核，持久化取消/父deadline/坏journal优先于迟到返回或降级。没有Run时保原一次future.result路径及错误。实际工具抛TimeoutError仍按原TOOL_TIMEOUT处理，不误当未完成未来而循环重试。

停止只退出调用方等待，不future.cancel、不重试、不释放尚未真正完成的槽。done_callback只在future完成时归还槽，原复制的owner/context保持；Run终结后旧worker不能提交新state/观测/final。现有TOOL_TIMEOUT仍may_still_run=true，取消保持原JobCancelled，HTTP取消接口继续underlying_calls_stopped=null/committed_artifacts_rolled_back=false。此次不新设工具in_flight统计或声称直接SDK已杀死。

provider_pause只对绑定持久化journal的Run增加分段等待；该条件正对应可接收持久化取消的执行。按原budget.clock计算原总间隔和父deadline，每小段后复核context及原外部cancel_event；无journal/无Run的既有本地Event/时间合同保持。无wait方法的受控Event沿短sleep路径；0间隔不附加sleep；不改变业务请求次数/重试延迟参数。无DB失效降级绕过，坏意图/只读错误固定失败关闭。

50ms是等待检查切片，不是生产延迟保证；SQLite检查原2秒timeout、调度/存储压力另计。DB取消与已有预算的先观察停止原因保持，已截止不能改写成后来取消。本轮不扩所有直接socket/可选引擎、账户删除/保留或跨库事务。

## 验证与候选

隔离真实SQLite/进程lease、独立连接写意图、Event屏障暂停worker/间隔：调用方在worker尚未释放时观察停止；槽仍满，释放后可给新Run使用。覆盖调用前意图不占槽/不执行、完成与异常边界、native TimeoutError/原超时、父deadline、坏journal、unbound兼容、外部Event与虚拟clock/零间隔。不用固定长sleep猜阶段，所有线程在finally释放和join。

正常城市实际增强入口在受控地点transport阻塞期间取消，验证command/Run cancelled，无新public observation/final/STM，并留实际线程尚在的证据。缓存晚写不作本轮新增直接断言，旧缓存回归保持，不冒全交付链已原子化。另验证既有LLM sync/stream/async循环对持久化意图的实效，可复用真实适配器的合成transport；不替换模型/阈值/排名或用新真实服务额度。checkpoint错误与终态不被吞成partial/模板。

actual-release基线65源限定候选，新增本轮测试模块与原75模块/8类39基础合同。只改2已有源，其余63 SHA保持；AST核对类其他方法/RunBudget及provider其他函数，保dirty政策/因子/KB隔离。root自检不当独立审阅；实际结果分别记录，测试数不替代独立质量/真实服务/浏览器验收。当前不部署，后续须完整限定候选/测试/SHA/备份/回退/受管机制。

## 回退与未完成

扩展22项首次在21个进度点后最后async用例未退出，根按Ctrl-C结束，未产生最终XML，不能称22通过。先保中断记录，后对同一async用例使用30秒子进程总上限/8秒faulthandler及正常本机权限诊断；定位前不把它当产品缺陷或跳过验收，也不启动重叠执行。原两个修前反例失败及初实现2过保留。

有界async诊断在正常工具批准后1项通过（进程5.64秒），随后完整22项在60秒总上限内通过（测试3.31秒/进程5.19秒），产品无需修正。首次无faulthandler栈且被手动中断，不能仅凭后续权限差异断言确切根因；中断不当成功。保诊断日志/XML与总进程结果，原A11旧浏览器鉴权超时也不借此宣称解决。

root差异复核发现一个真实竞争窗口：50ms future.result等待抛超时后、done()检查前，future可能刚刚成功/失败完成。不能因done()==true便把等待切片超时误标为整个工具超时；必须再读取已完成future的真实结果/异常（仅重复读回执，不重执行工具）。增加确定性的Future屏障反例，覆盖成功与ValueError；真实future内TimeoutError仍原类别。冻结当前2产品/测试；停止尚未完成的首累计回归并保中断记录，不把旧候选计成功；新产品修正后重建候选/重验有依据。

最终累计运行的30秒faulthandler在基础任务source_binding读文件时输出栈，随后该模块9项继续通过。摘录保留；这是诊断阈值触发，不是失败/硬超时，不从一个文件读取栈推断生产延迟或磁盘根因。

回退两个源到冻结loop35，不删取消表或用户资料，原API/回执/事件/已存产物保留；回退后等待感知退回已有边界。生产release/域名/data-prod/8001/隧道/网络不变。地图仍待已请求安全控制台；旧4次模型额度用完，检索/Jev20题先审与自然人实测依赖保持。工作结束归档失败/命令/源/结果，更新operations、PROJECT_MEMORY及逐项台账；11项与automation继续ACTIVE。
