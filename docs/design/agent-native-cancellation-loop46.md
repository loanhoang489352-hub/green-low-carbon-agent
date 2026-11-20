# 第46轮：原生取消在命令与传输边界保持一致

2026-11-06，Asia/Shanghai。按四份入口文档续接，D2已完成且无工作运行。本轮A03/A01选择实际异常分类缺口，不复查或重复维护D2，不启用新模型/排序/阈值。

## 证据与范围

RunContext已将asyncio.CancelledError归为cancelled并原样抛出，但CommandLedger.fail只认JobCancelled，导致同一轮Run取消/command失败。ChatJobStore也只捕获JobCancelled，原生CancelledError落入finally的未知BaseException失败路径，审计500而非499。trace SSE不捕获原生取消，simple SSE两种取消均可能越过已发送的SSE头；JSON原生取消可能断连接。实际release JSON尚无第41轮JobCancelled包装，不能把root累计chat.py整体复制上线。

root仅改三源：agent/commands.py、server/chat_jobs.py、server/routers/chat.py。严格识别asyncio.CancelledError与原有JobCancelled，不按名字猜、不吞其他BaseException。命令分类cancelled/CANCELLED仍bare raise原对象；Run/async owner异常不转换成JobCancelled。job复用原cancelled/audit499/无最终结果/真实worker退出回收路径。两个SSE在已开始的流内发cancelled={}，不输出done/error或异常消息；JSON复用现有409 CONFLICT/reason_code=COMMAND_CANCELLED固定回执，清理LLM身份与账户槽。SystemExit/KeyboardInterrupt、普通业务错误/同名伪CancelledError和预算/冲突原语义保持。不改变停止底层SDK、已有意图、版本/幂等、线程池容量或参数。

本轮root命令修复依赖未发布Run体系，仅本地验收。另从**D2后的实际release**生成精确两源兼容候选：chat_jobs只加标准库CancelledError并扩原except元组；chat.py只加取消import、simple/trace SSE取消分支及legacy JSON包装。JSON采用root已有固定停止回执，不引入command/run新模块或新schema。限定AST回退差异后必须与实际旧源相同；严禁整文件覆盖root的commands/Run/jobs持久化/新路由接线。

## 验证与隔离

先留root与实际release的真实修前失败，再实现。共享传输测试在root与候选均运行，覆盖两种真实取消、JSON/SSE/jobs、审计499/持久回执/原异常身份、结果不发布、身份/槽清理及重用；普通异常、伪同名、SystemExit/KeyboardInterrupt不误归取消。实际RunJournal/CommandLedger合成库验证同Run/command同为cancelled、旧编号不再执行；原async取消/持久取消/命令与入口测试保持。用Event确定worker阶段，finally释放/关闭所有测试线程，底层SDK仍可能退出中，不称强杀。

构建隔离两源release候选，排除任意data/reports/logs/DB/.env/用户产物；继承D2已过27模块与新共享传输测试，保旧测试原断言。审计阻断非本机网络，原真实AMap冒烟不放行且跳过，所有DB/账户/模型响应合成。按影响面验收，不把本批结果当累计73源、独立任务质量或实测收益。

## 限定发布与回退

验证补充：trace SSE原协议在取消后仍发一个`end={}`关闭帧，保留这一兼容语义；`cancelled={}`才是取消状态，`end`不代表成功或产物。simple SSE取消路径没有关闭帧。测试须核对实际已注册的`/api/chat/stream-trace`，两种流均不发`done`或`error`、不泄露异常内容。隔离测试的Windows原生asyncio需创建回环socket，沿正常审批使用本机权限，审计钩子继续禁止非回环外连。

沿用用户已授权的修复/限定发布范围，不开启新监督器维护周期。先准备两个旧源/manifest备份、候选SHA、非目标指纹、测试和精确回退；核当前实际run/三身份/计数，至少两次app加载余量后才发布。仅原受管restart_app一次，保同一监督器/命名隧道/run、greenagent.top、data-prod、8001及网络；失败最多一次精确两源/manifest回退与app加载。不整包prepare、stop/start或改计数，不执行旧被阻断额外监听审查。

继续使用D2已验证的固定系统TLS顺序批次验证公开首页/health/ready/能力报告共8项；默认Schannel证书/同域名/直连，不改TLS/网络配置，不通过生产账号/chat/模型或地图造取消测试。核两个目标、manifest、其余源/配置、D2五源及原HTML保持。新模型/地图请求及预算0；若实际基线、权限或余量不符则仅留下本地候选，继续独立工作，不扩已批准维护。

回退只恢复两旧源/manifest，不碰业务数据或第45轮工具/取消表；原release仍为D2基线。只有两个传输兼容源可以部署，root命令修复未随发。结束归档失败/测试/差异/SHA、实际发布状态与限制，更新operations、PROJECT_MEMORY及A03/A11。11项与automation ACTIVE，不以本次取消修复代替完整架构验收。

## 发布后核验时序补充（2026-11-06 03:31）

受管restart_app已返回新应用身份且local_ready=true，但监督器状态文件仍为starting；原包装器立即断言running导致发布及回退前检查失败，未执行文件回退或第二次重启。两份starting证据保留，随后原run/监督器/隧道保持，状态自然变running。此时不能重复publish或维护。先保留失败记录，单独执行只读恢复核验：原身份与server计数恰增1、两个目标/新manifest、665非目标/保护配置/D2五源与候选测试SHA全部核对，再运行原8项HTTP。全部通过才在新的恢复回执写已部署；旧失败记录不覆写。否则沿原至多一次精确回退，不因状态刷新时序扩大控制范围。

包装器后续仅本地补强：三次有界只读观测中允许starting/connecting等待，仍须每次先核原run/监督器/隧道/应用身份/计数；仅running且ready才通过，failed/未知状态立即拒绝，持续过渡三次拒绝，不在等待中停启。真实已运行应用的恢复核验无需更改或再次执行发布流程。补三项合成时序/身份反例，并保存原九项版本，不能把合成演练算真实回退证据。

过渡状态两次观测间各等2.5秒（原监督器循环在写状态后sleep2，edge_ready单次timeout2），避免原0.3秒间隔在一个刷新周期内耗尽三次；非过渡的false readiness仍按原0.3秒。最多等待5秒仍不承诺监督器必然就绪，持续过渡继续失败关闭并保存快照，不能通过额外重载解决。延迟只影响本地运维核验，不改受管控制器/网络/产品参数。
