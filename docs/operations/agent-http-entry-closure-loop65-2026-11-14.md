# 第65轮：HTTP聊天执行入口统一与未就绪分支拒绝

2026-11-14。依据[设计](../design/agent-http-entry-closure-loop65-2026-11-14.md)与[第61轮只读审查](agent-protocol-release-review-loop61-2026-11-14.md)。状态：已设计、已实现、已本地验证；**未部署**，未改第61轮冻结候选、共享记忆/台账或生产。

## 实际修复

`src/server/routers/chat.py`只改变register_chat_routes内四个函数：chat转入同一core.chat_enhanced，bounded_turn允许基础入口编号并沿既有命令校验/异常映射；两个独立旧入口agent_react/chat_stream_sse明确503、`reason_code=EXECUTION_PROTOCOL_NOT_READY`，在任何模型、工具、SSE头与定位操作前拒绝。其余路由AST完全保持，限定diff和核验结果已保存。

基础HTTP保留原message/conversation_id/intent/suggestions/tool_result五字段，追加personalization/trace，传递start_new、plan_action、命令指纹与同样的定位来源；登录身份覆盖伪造user_id。没有改变core.chat旧内部调用者、增强JSON、stream-trace、jobs或请求中的env/global开关。独立graph流/ReAct客户端现在明确不可用，是有意收紧，不能宣传这两个引擎已经接入全部协议。增强入口内部的graph/ReAct质量待办仍保留。

## 验收与保留失败

先运行11专项，真实**6失败、5通过**：基础编号被拒400、无编号仍进入legacy、取消映射未达、独立引擎进入模型/SSE操作；原始日志/XML保留。修复后11项通过，再补外来会话403和浏览器定位转发两个边界，最终13项专项全部通过。

真实isolated core/STM/CommandLedger深测基础HTTP同编号冷重放：业务只执行一次，同Run、2条归档，伪造账号不生效；不同正文同编号409，缺/空白/过长正文、坏编号在执行前拒绝；无编号兼容、原五字段、原生取消固定409及持久cancelled通过。两个独立入口503且零模型/定位/头写、仍要求鉴权。此处没有模拟“指向enhanced”就当幂等成功，确实读取了持久命令回执与冷STM。

首相关回归86通过、2个旧期望失败：原第46轮将独立stream视为可执行SSE并期待cancelled；现入口必须先503。按设计仅增加这一路径的固定503/空SSE头/空帧/LLM身份清理/并发槽释放断言，stream-trace原取消分支保持。第8轮unsupported编号路径从三种缩到两个仍不支持入口，现基础编号语义由本轮真实测试接替；没有删除另外两项。

最终使用`.venv`运行本轮13项、第8轮45项命令、原16项传输取消、16项polling，**共90通过、0失败、0跳过，1警告，15.77秒**。边界审计5359次合成SQLite连接、外部网络尝试0、数据库越界0。旧失败日志没有覆盖，结果不与此前轮次相加当独立质量。

```powershell
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop65/run_tests.py before
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop65/run_tests.py new
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop65/run_tests.py related
$env:LOOP65_RESULT_PREFIX='final-related'
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop65/run_tests.py related
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop65/verify.py
```

## 文件、回退和下一步

chat.py前SHA：`48370e6af4e53ce8de775f32ad04c18edf7a45eed849548883973aa39ac16252`；后SHA：`b27ca9197127c21331a9cd6706aed2c02f07daf62c81057206aa1a0f2489d856`。专项测试SHA：`d1821f25846fdbaa3bc22d586c0030aaebf970ab5950d63a943b5416b36a6330`。两个兼容测试文件SHA及所有证据SHA见[cycle65-result.json](evidence/architecture-loop65/cycle65-result.json)。备份`.dev-run/architecture-loop65/before-chat.py`保留，回退仅逆转限定diff及对应测试合同，不能覆盖其他dirty变更；回退会恢复已知绕过风险。

未部署、未访问生产数据、未控制进程、未增加真实模型/地图请求；父任务须将65与62/64按依赖移植后重新联合验收，仍不可跳过61列出的独立质量、可选引擎/正常带检索启动、新真实服务预算和用户20题先审。此处关闭的是公开入口的一部分协议绕过；不证明所有产品写入口、Run/STM跨库原子性、自然人收益或11项已完全完成。

## 主候选merged7兼容续验

主会话第61轮合并72目标候选的merged7运行在978通过后，停于第17轮`test_http_transports_show_fixed_wait_error_and_no_done[legacy-LLM_WAIT_TIMEOUT]`：这是65明确关闭旧独立入口后尚未同步的旧SSE期望，不是模型等待合同被放宽。原merged7失败由父任务留存。续查选中100模块的AST字符串及第17轮动态path分支，确认第17轮legacy等待两参数与第4轮legacy冲突一例仍按旧合同；第8轮unsupported编号和65新增固定拒绝已正确。另把46旧独立stream拒绝用例补显式业务调用计数0。

本次仅修改三个测试函数体：`tests/test_llm_wait_loop17.py`的HTTP等待合同、`tests/test_state_versioning_loop4.py`的legacy冲突合同、`tests/test_transport_cancellation_loop46.py`的SSE取消合同。三个函数decorator/参数化及其余文件AST核对保持；参数未删。仅legacy两入口期待固定503/EXECUTION_PROTOCOL_NOT_READY、空SSE头帧、无执行、线程身份清理和可重新取得同账号inline槽。增强JSON/trace/jobs等待、取消、预算所有原断言完整保留。产品、候选61和共享台账没有修改。

第一组扩展147项全过（1警告、19.91秒）后为46补显式计数，再按相同147项最终复验；结果与精确SHA见[兼容续验结果](evidence/architecture-loop65/compat-result.json)。边界审计和红绿日志分别保存，不覆盖此前90项与merged7失败；这些重叠回归不累计成独立任务质量分数。命令为 `.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop65/run_compat_tests.py related`，由`LOOP65_RESULT_PREFIX=compat-related/compat-final`分开保存。最终测试副本由父任务同步至候选后继续联合验收，本子任务不改发布状态。

最终147通过、0失败/跳过、1警告、54.20秒；审计5905次合成数据库连接、外网和越界0。第一次证据核对时测试尚未结束而缺boundary文件，未将中途日志当最终通过；等待结束后重新核验并刷新证据SHA。三个最终测试SHA分别为：17 `bcbcb7b50fc7fe73e36a2f6d5f739971c44d812ab1a83c14cccc97b720c1fdde`，4 `ad2cc46000f596294db98fc2582dbe3e9d5a2811d1147545db4e532867395cf4`，46 `1fd763726831c8d7a9baa5f372b67ee591d0ef4b1f6f58c391120b175733f814`。此前90项记录内46旧SHA仅指当时版本，以本补充为最新。
