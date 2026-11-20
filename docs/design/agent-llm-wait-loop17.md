# 第十七轮：同步模型等待上限与在途观测

2026-11-01，承接loop16/A03。先读PROJECT_MEMORY、loop合同、架构审查、台账及实际release，仍20261013-002655-93aa2b。范围为本地实现/合成验收，不发布/重启/生产迁移，不追加真实模型或旧4次额度，不改greenagent.top/data-prod/8001/隧道/网络。

## 依据与选择

已接线native timeout与合作检查，但同步SDK若忽略timeout，线程仍在请求中，调用者不能按父预算退出。工具运行时虽有4线程容量，其future.result(timeout)会混淆SDK自身抛出的TimeoutError，且工具内部调用模型共用线程池可能互相等待。故同步模型另设有界执行器，复用已有4线程容量惯例，不新增选模/评分参数；等待上限取既有native timeout与Run剩余时间的较小值，不新设业务时限。

本轮独立完成6同步client非流式推理（共同SDK四类、MiniMax、Baidu）及Baidu OAuth。SDK stream创建/next/close和OpenAI异步总等待本轮不迁移，继续loop15/16合作守卫，留下一单元处理资源所有权与异步取消；不能宣称所有模型已硬中断。

- 新agent.llm_wait提供只在有Run时启用的共享有界线程池；无Run仍按原native调用，不把无归属后台冒充已统一。单次非阻塞容量入场，不建立无限队列；复制ContextVar到worker，原SDK参数与原生timeout、逻辑admission、重试策略保持。sync helper在原llm_transport_attempt内部运行实际I/O，原尝试计数仍每个真实已启动调用一次。
- 用wait返回的done集合区分等待超时和worker真正抛出的TimeoutError；原生TimeoutError保持原重试/回退合同。等待侧以monotonic墙钟限制本次等待，并轮询父Run停止；不使用可推进测试时钟的cancel_event.wait。没有Run时不调共享执行器。
- 容量占满拒绝LLM_CAPACITY（未启动）；native等待上限耗尽记LLM_WAIT_TIMEOUT，父预算先耗尽仍RUN_DEADLINE，取消仍JobCancelled。新增两种停止在RunBudget锁内锁存，停止不落mock/新重试。超时不强杀worker、不提前释放槽位、不自动重放；真实worker完成后才归还容量。
- RunBudget在锁内记录llm_in_flight和llm_wait_scope=bound_sync_client_operations，覆盖推理与OAuth。终态journal保存当时快照，不回写伪造“现在已结束”；in_flight>0只表示本进程未回收的合成/实际操作，不能推导服务端是否生成或计费。完成回调只回收计数/容量，不写任务/响应/数据库，不吞停止后迟到结果。首次停止原因仍优先。
- helper只有I/O，Baidu OAuth的请求与JSON解析在worker内，token必须在调用方通过检查后才保存。其他response解析保持原逻辑；完整HTTP体本就由既有非流式调用加载。无业务提交在worker内，先前副作用不回滚。
- 固定安全公开投影仅对新增两类停止展示code/固定message/may_still_run；不外泄provider原文。同步JSON仍走既有DEPENDENCY_DOWN=503（附reason_code及布尔），两个SSE错误和jobs用相同受限信息，不发布done。原配额/deadline公开语义不额外扩展；取消的在途状态保存journal，不伪称强杀。

## 验证与证据

先冻6源码及SHA，保存SDK忽略timeout和在途计数缺失的真实反例，再实现。受控Event阻塞I/O，测试finally释放并shutdown拥有的pool，绝不留无人回收worker；覆盖六同步provider/OAuth、Run deadline/取消、native TimeoutError可重试、容量占满/完成后回收、并发、同Run身份/预算、迟到结果无提交/原终态journal保持、无Run兼容、固定错误JSON/SSE/jobs及实际增强命令不重放。

测试只用隔离合成库/账号和受控SDK/HTTP；外网守卫、异步回环按正常批准，旧4次额度不复用。actual-release承接36白名单加新helper，相关与累计回归及8类39条件foundation gate，记录失败/修正、源SHA/diff/观测，gate通过不等于release可发布。

## 回退与未完成

只恢复本轮冻结文件/移除helper接线，保留其他dirty及Run/任务/用户数据；JSON观测扩展无schema。发布仍需完整受管门禁/SHA/备份/回退与既定重启限制。线程不能强杀，退出进程仍可能等待挂起线程；独立第三方/后台、流式资源等待、async总时限、跨库/恢复/保留/有限revise/其他领域、20题先审/真实provider/自然人实测均未完成。
