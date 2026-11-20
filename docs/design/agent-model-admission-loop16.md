# 第十六轮：逻辑模型调用归属与Run结束边界

2026-11-01，承接loop15/A03。先读长期记忆、loop合同、架构审查、台账及实际release；当前仍为`20261013-002655-93aa2b`。本轮实施/隔离验收，不发布/重启/迁移生产，不读或外发生产用户资料，不追加真实provider，不复用旧4次额度。不变模型/温度/tokens/重试次数/Jev参数/排序及默认7模型配额。

## 依据与设计选择

admit_model目前只在城市日程候选与家庭reasoner调用前，ReAct由BudgetedLLM另行计数。普通客户端、understanding/画像等若直接调用这些已接线client，虽有父时限与transport计数，仍可不扣模型配额。简单给每层chat加扣数会把领域、路由、客户端和重试重复算；给整个调用栈“免费模型”标志则会漏掉真实第二个请求。RunContext的checkpoint还未检查终态，复制ContextVar后可能继续使用已结束Run。

采用可独立验收的单次预留合同：

- 新agent.model_admission提供reserve_model_call与native_model_call。预留在当前预算上先占一次，包含预算身份、active/consumed及锁；真实原生模型入口原子消费一次，否则另扣一次。退出立即失效并重置ContextVar，异常/取消不泄漏；不退还未使用admission（保持原领域先占语义，不等同计费）。不要把嵌套调用都当别名免费；第二个真正模型入口要再次扣数。
- 预留可经copy_context/同Run异步子任务共享，但最多消费一次；失效预留不能被迟到任务使用，不允许显式换一份预算重置父配额。无当前Run/无显式独立预算时保持旧客户端不额外扣数；BudgetedLLM带独立预算时仍能给受控/第三方client预占。
- 将两处领域admit与BudgetedLLM改为有界reserve上下文；保留旧admit_model本身的原子扣数API，不给它隐式、可能泄漏的“下一次免费”状态。仓库实际业务调用点全部迁入有界预留；外部自写代码如手动扣数后再调原生client，应使用reserve以表示同一次调用。
- 原生入口只包同步SDK共同方法、MiniMax/Baidu实际chat调用、OpenAI.achat及SDK stream逻辑请求；路由/别名guard不再扣一份，SDK重试和chunk只增加已有transport观测，不增加逻辑model_calls。Mock/缺客户端的直调不伪算真实模型；已有领域预留/代理包含受控client时仍保留一次admission。OAuth仅transport计数。
- 新预算model_call_scope固定为domain_reservations_and_configured_native_entries，journal仅在输入具有合法计数和该固定scope时投影；旧记录/旧输入不补成新语义，无schema变更。字段仍是admission，不能当实际成功推理/费用。
- RunContext.checkpoint先保持既有首次停止优先，再拒绝created/running以外状态的工作。终态可以读取summary并完成既有底层journal终结，不允许复制context启动新模型/工具或状态/计划提交；不改已完成回执/消息。

补充边界：旧admit_model/admit_tool入口也先检查Run终态，仍各自原子扣数。显式嵌套两个reserve表示两个独立admission，不推测其意图合并；路由/原生别名不新建reserve。跨预算身份比较使用对象身份，避免dataclass值相同误当共享预算。普通异常/CancelledError不被预留退出检查替换，finally必须撤销预留；原生Task取消仍沿用loop15拥有者记录。

## 验证

先保存直接client配额零/重试重复扣数风险/复制终态上下文反例，再实施。覆盖6同步client、async、stream/空流回退、路由别名、独立BudgetedLLM、领域受控client/真实方法链路、异常/取消/新Run、并发单预留多请求、预留失效/预算身份拒绝、终态复制及journal scope白名单。所有SDK/requests/httpx合成，Windows asyncio只需内部回环。

loop15旧direct-SDK测试原明确断言逻辑次数0，按本轮新合同更新为1并保留transport次数和原参数/重试断言；这与本轮配额覆盖修复一致，不改模型/配额上限迎合测试。其余正常增强一候选仍为一次，内部真实第二次不得漏记；用正常隔离runtime验证命令失败/重放与journal。

actual-release承接35源文件白名单，加新model_admission，修改既有helper/runtime/两个handler/client/journal及checkpoint；限定相关和组合回归，保存修前源码/失败/SHA/diff/观测，foundation通过不放行release。

## 限制、下一步与回退

本轮先完成逻辑归属，阻塞SDK/next的总等待和仍在途状态留下一单元，不能称强杀SDK；时限/取消继续按loop15的合作边界。不覆盖自定义绕开这些入口的第三方transport、无Run后台或全部独立Graph分支；后台需独立预算/归属，不能把无Run兼容冒充已经受管。扩大已接线逻辑配额覆盖后，原来绕过的多请求可能更早耗尽，这是固定配额的新覆盖，不改先审参数。跨库恢复/保留、有限revise及真实provider/独立审阅/实测仍待。

回退只恢复本轮冻结文件/接线，不删Run/任务/用户数据，新JSON scope兼容旧读；不覆盖其他dirty工作。当前无线上回退。正式发布继续完整受管门禁、SHA/备份/回退及既定重启限制，保留greenagent.top/data-prod/8001/命名隧道和网络。
