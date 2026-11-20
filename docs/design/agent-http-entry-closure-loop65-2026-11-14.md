# 第65轮：HTTP聊天执行入口闭包

2026-11-14，第61轮只读审查确认的三个可达绕过入口，用户已有并行修复授权。只改server/routers/chat.py与相关测试，不触碰core、commands、候选61、共享台账或生产。

## 目标与取舍

`/api/chat`沿同一账号身份、并发门禁和异常映射，转入core.chat_enhanced，使用同一command_id/fingerprint、start_new、plan_action和定位输入规则。保留原message/conversation_id/intent/suggestions/tool_result五字段，追加personalization和trace供调用方观察Run与命令回执。未给command_id仍沿已有兼容执行规则；给编号必须校验和持久幂等，不静默忽略。基础core.chat本身保留给明确旧调用者，本轮只统一公开HTTP入口。

独立`/api/chat/stream`原构造graph并直接运行，`/api/agent/react`直接运行工具循环，两者未验证完整command/Run合同；不在请求中改env或全局引擎，临时统一明确拒绝503、reason_code=EXECUTION_PROTOCOL_NOT_READY并指向增强聊天/stream-trace。保留路由鉴权、输入大小与并发门禁，拒绝发生在模型、工具、画像、定位、SSE头或消息写入之前。现有增强入口内的ReAct/graph分派不变，相关质量验收仍待独立完成。

## 验证、兼容与回退

先写真实修前失败：同编号两次基础HTTP调用不得重做业务；不同正文同编号冲突；异常取消固定409；旧五字段存在；缺消息/编号非法/外来会话拒绝；两个独立未就绪入口固定503且零业务、零SSE头。复用真实isolated core/STM/CommandLedger验证跨重启回执，不只spy转发。已有unsupported-entry测试缩到仍不支持编号的两个入口，原三项改动依据在此留痕；不能放宽增强入口回归。

所有SQLite/TEMP在本轮合成目录，禁外部网络和生产数据库；保存red/green原始日志和SHA。本轮没有生产部署，回退只逆转三入口及bounded允许列表的限定diff，不覆盖其他dirty工作。新增拒绝是明确能力收紧，影响旧独立graph流/ReAct客户端，正常增强JSON、stream-trace与jobs继续可用；需前端/兼容联合验收后再考虑发布。不能据此标记11项完全完成。

首相关回归86过2旧期望失败：第46轮的独立stream取消夹具原预期200后cancelled，现合同应在任何执行/SSE头前503。仅为此路径增加503/固定reason/空头空帧/槽位释放断言；同测试stream-trace取消分支与其他所有取消断言保持。失败日志封存，不将合同收紧伪装无兼容影响。

主集成merged7在978通过后，第17轮等待合同legacy/LLM_WAIT_TIMEOUT旧期望失败。续审第61轮全部选中模块的AST字符串与动态path分支：还需修第17轮legacy等待两参数和第4轮legacy冲突一例，保留参数；统一为503/固定reason、无SSE头帧/零业务执行/LLM身份清理与并发槽释放。增强JSON、trace、jobs等待与取消/预算断言保持原样。产品和第61轮候选均不改，新增独立兼容验收与SHA后由父任务同步测试。
