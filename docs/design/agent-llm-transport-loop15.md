# 第十五轮：模型传输重试、流式与异步停止边界

2026-11-01，承接loop14及A03/A11。先读长期记忆、loop合同、架构审查和台账；实际release仍`20261013-002655-93aa2b`。只读确认src/llm/client.py工作区与release同SHA（ce2ff6e6…4d039），无其他dirty改动需要顺带打包。本轮先实现/隔离验证，不上线/重启/迁移生产，不请求真实服务或复用旧4次额度；Jev20题及模型/参数/排序先审保持。

## 现状与范围

4个兼容SDK客户端共用_call_openai_sdk/_with_retry；MiniMax有独立循环，Baidu REST和初始化OAuth分别处理；OpenAI.achat另有httpx异步重试。原生timeout独立于Run，退避不能取消，所有Exception可被包装成mock/error。SDK stream创建有重试，但取chunk前后无父检查、未显式close，中断也在finally记success=true；外层chat_stream可再落非流式。Bayesian路由捕获停止后会记模型失败，污染提供商观测。

## 实施合同

- 在现有provider_runtime增加llm_transport_attempt，复用当前Run检查/剩余timeout，不接收URL/正文/用户身份。新增独立llm_transport_attempts及固定scope=configured_client_hooks_including_auth；原provider_attempts仍仅旅行HTTP，旧记录不改名。journal白名单增量投影，无schema。此计数是客户端可见传输admission（OAuth也算），不是实际计费/SDK隐藏出站数，也不替代逻辑model_calls。
- 同步OpenAI/Zhipu/Ali/DeepSeek的每次create、MiniMax每次create、Baidu每次POST与OAuth GET接尝试前后检查，native timeout取原配置与父剩余较小值。OAuth原GET无timeout，补用既有_llm_timeout默认30秒上限；不改其他重试次数、温度、token、thinking、模型或路由参数。SDK工厂原max_retries=0保留；普通网络/参数故障按原分类回退。
- 同步chat/路由及achat使用共同调用前后guard（保留wraps/协程签名），仅执行检查、不二次扣逻辑model_calls；覆盖mock和解析后的最终返回。HTTP尝试仍在实际create/POST等处计数，避免包装层或chunk被误算成多个请求。Baidu token先在受控尝试内解析，检查通过后才保存到实例。
- _with_retry/MiniMax退避改可取消且受父时间约束。预算/scope/journal异常先传播，不能被重试、mock或路由错误响应掩盖；mock出口也复查父Run。Bayesian只对真实提供商结果继续原记录，不把用户取消/预算停止当模型故障，不改选择或后验参数。
- SDK stream创建每次计一次transport，取chunk前后/输出前检查父Run；中断不退回非流式产生新请求。finally显式关闭已有stream，未正常消费结束不记录success=true。普通非停止的旧回退政策保留，不在本轮重写重试/模型选择策略。
- OpenAI.achat每次httpx调用接同样scope/timeout及停止传播；异步退避使用合作检查与asyncio.sleep，不阻塞事件循环。无Run时按原异步sleep/重试行为，原任务取消保持Python异步取消语义。正常Run Event取消仍抛JobCancelled。

## 验证与候选

先冻结修前源码及受控反例：SDK取消后继续重试/mock、迟到成功、流式迟到chunk/失败指标/资源关闭、异步超时或退避取消。修后用对象正常方法+受控SDK/requests/httpx，不能用真实凭据；覆盖6客户端、OAuth、retry成功/失败/不重试类别、原native kwargs、流式chunk/空流/中断、异步Event/任务取消/并发隔离、Bayesian不记假失败、mock停止、journal字段白名单、无Run兼容、正常增强领域实际LLM客户端链路。

在loop14的34源文件白名单上精确增加src/llm/client.py，修改已有预算/helper/journal；测试新增相关LLM契约/可靠性/mock/async模块，先排查其受控范围。通过后组合回归+8类foundation gate并冻结SHA/diff、失败、观测。该gate仍不是release_eligible，不以模块数/受控耗时冒充质量或真实服务验收。

扩展核验补充：旧可靠性测试期望auth_error无详情、旧mock测试要求正文出现mock字样，均与当前release契约不同。先用actual-release冻结源码复现，再改为检查分类前缀/空错误正文/不重试，以及model=mock/非空内容/不触发SDK；不修改产品输出迎合旧断言。保留旧测试和原失败XML。

原生asyncio任务取消补充：拥有Run的协程被Task.cancel时，RunContext原catch-all会记failed。补识别CancelledError，保留该异常语义、记cancelled并锁存CANCELLED，阻止共享该预算的晚到新尝试；可信cancel_event提供set时同步唤醒等待线程，自定义只读Event仍由预算锁存停止。不清已发生副作用，不把显式取消作为提供商错误。此变更精确加入已有run_context.py，先冻结源并留反例，不新增schema或改变配额。

## 保留边界与回退

本轮不重新定义逻辑模型admission归属或扩大/改变配额；Jev/understanding/画像等通过这些客户端发出的transport能观察并受父时限，但未经过已有admit_model的逻辑调用仍待下一单元统一，第三方/独立/后台未绑定Run的调用不能称已纳入父预算。无Run兼容不能消除后台独立成本。原生socket/httpx超时并非总响应体硬墙钟，不强杀阻塞SDK/next()；只在检查边界停止新尝试/迟到产物，保留需进一步传输治理的限制。

仅恢复本轮冻结源文件可回退；新增JSON预算字段兼容旧读，不删Run/用户数据，不覆盖其他dirty工作。正式发布仍需完整受管门禁、SHA、备份/回退及重启次数限制，保持greenagent.top/data-prod/8001/命名隧道/网络。下一步逻辑模型调用scope归属、有限revise及完整验收/阶段发布。
