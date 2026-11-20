# 第46轮：原生取消一致性及两源兼容发布

2026-11-06，Asia/Shanghai。设计先行：[设计与发布后时序补充](../design/agent-native-cancellation-loop46.md)。续接D2实际release，不开启重叠任务。状态：**三源已实现并本地验证；其中legacy传输两源已部署并核验，Run/command分类修复未部署。11项与automation仍ACTIVE。**

## 实际问题与实现

RunContext原本已识别asyncio.CancelledError；CommandLedger却把同一轮记录成failed。jobs也只捕获JobCancelled，原生取消跳过Exception兜底后被finally归失败/审计500；JSON可能直接断连接，simple SSE连原有JobCancelled也未显式处理。

root只改`src/agent/commands.py`、`src/server/chat_jobs.py`、`src/server/routers/chat.py`：严格按两种实际异常类型识别，命令仍原样抛出原对象；job取消回执/无result/审计499，直到真实worker退出才释放账户与容量；JSON固定409 CONFLICT/reason_code=COMMAND_CANCELLED，两个SSE发cancelled={}。trace原end关闭帧保留，不等于done成功。普通异常、同名伪异常、SystemExit/KeyboardInterrupt不归取消；身份与槽清理、旧编号不重放均验证。

实际D2 release尚无root累计Run/commands/持久jobs，故从其旧源只补两个传输文件。限定AST反向还原等于两个原源，root三源也有逆变换检查；未把root整文件、新路由、新schema或第45轮工具混入生产。70个其他已跟踪产品源保持。三个root最终SHA及两个部署SHA见[结果](evidence/architecture-loop46/cycle46-result.json)。

## 测试与失败留痕

测试入口：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop46/run_tests.py <模式>`。每模式独立DATA_DIR、空ENV_FILE、合成账户/钥匙/工具响应，mock模型、离线库；审计钩子禁止非回环连接。Windows asyncio原生事件循环需本机回环权限，按正常审批执行；未放开外部provider。

| 范围/模式 | 实际结果 |
|---|---|
| 首次修前root / legacy候选 | 3失败 / 2失败，含原生取消未处理线程警告；日志保留 |
| 精确before源重现：root-before / candidate-before | 3失败、1警告、6.10秒 / 2失败、1警告、5.02秒，独立XML与源SHA |
| root-focused，6模块 | 145通过、1旧utcnow警告，104.27秒；含24个新产品合同 |
| candidate-final，原27模块+新共享传输模块 | 566通过、4旧跳过、10旧警告，174.70秒；其中16个新共享合同 |
| 发布前两源操作/回退演练 | 9通过，10.49秒 |
| 发布后仅本地监督器过渡补强 | 最终12通过；原9项、3个starting/connecting/持续过渡/身份时序合同，无新增真实控制 |

原27模块源码、conftest、pytest.ini SHA与已验证候选保持。root审计记录31次本机连接、非本机0；候选19次本机连接，旧AMap真实冒烟8次DNS在连接前被阻断并跳过，真实模型/地图请求0。各组有重叠，不将145、566、12相加冒充独立用例或全架构质量验收。

过程缺陷如实保留：首次红XML被后一次同名smoke覆盖，原红日志仍在；因此另用精确before源重新复现并保存独立XML，未伪称原XML保留。扩大测试最初写错trace URL（实际为/api/chat/stream-trace），修正后发现测试错误地禁止原trace end关闭帧；两次各2失败日志留存，恢复兼容断言。首次沙箱内asyncio socketpair挂起，按核对过的本轮测试PID/命令终止该测试，正常审批权限下重新验证，不操作生产进程。候选首次两个patch脚手架定位错误发生于隔离目录，最终AST校验通过后才冻结候选。候选最终transformers导入曾触发30秒诊断栈，最终自然完成通过，没有以超时替代结果。

## 限定发布与恢复核验

实际基线：`.public-run/releases/20261013-002655-93aa2b`，D2后的manifest SHA `ea0df1743788ca5ea36117eb1e6d734a348f2c98569b22fb5e60ec15a28e415d`。备份两旧源和原manifest，冻结665个非目标opaque指纹、5个保护文件及D2五源。原始manifest含历史私有产物路径，只保留运维目录备份，没有进入普通证据归档。

发布前正常自动审批通过，核本机/公网首页、health、ready、能力报告8项200；原run `1ddea3b8913b4cad836b9a9df82df398`，监督器14656/应用46604/隧道38780，server/tunnel计数0/0，保留一次回退余量。用户已有修复与限定发布范围内，仅两源+manifest应用，使用原受管restart_app一次；prepare0、维护stop/start0，回退加载0。

03:30:25原restart_app返回新应用43564且ready=true，监督器状态文件仍starting。包装器要求立即running而断言失败，回退前同一断言再次失败；**未恢复文件、未再次停启**。原[失败回执](evidence/architecture-loop46/publish-record.json)和两次starting/身份/计数快照保留，不能把该回执中的deployed=false当最终状态，也不覆写它。

监督器自然刷新running后，独立只读脚本`recover_verification.py`确认原run/监督器/隧道和URL、新应用身份及server计数恰增1；目标/manifest、665非目标/5保护/D2五源、测试与原发布包装器SHA全部一致，再完成8项HTTP核验。公网首个TLS批次超时code28，原协议允许的第二批四项均200；默认系统Schannel证书验证/同域名、无降级或改网络。**03:32:36恢复核验通过，实际两源已部署**，恢复过程改动/重载均0。当前以[恢复回执](evidence/architecture-loop46/verification-recovery.json)及[最终结果](evidence/architecture-loop46/cycle46-result.json)为准。

最终同run，监督器14656、应用43564（created=134383806186028197）、隧道38780，server/tunnel=1/0。greenagent.top、data-prod、8001、命名隧道/网络、D1 router和连接HTML及D2五源保持。能力报告仍generation0、未观察到的agent/travel未知，没有为验证预热真实服务。没有生产chat或原生provider取消实测；部署证据由合成合同、实际源SHA及公开HTTP组成。

后续仅本地加固包装器：每次先核身份/计数，starting/connecting不立即当running；两次间隔各2.5秒，覆盖原2秒状态刷新周期，三次仍过渡则拒绝，不追加控制。保留原部署使用的包装器与九项XML，最终12项新演练未再发布；最多5秒等待不是活性保证。控制器本身未修改，也未重试旧受阻的额外监听族审查。

## 证据、回退与未完成

本轮归档58个文件逐个SHA复核，见[证据清单](evidence/architecture-loop46/evidence-manifest.json)。含合成失败/最终XML、边界审计、两源差异、root/部署源、发布前后公开回执和失败恢复过程；排除DB、.env、原manifest、生产日志、原始对话/定位/私有产物。

回退材料保存在`.dev-run/architecture-loop46/release-backup`，需核当前目标仍为本轮SHA、非目标/身份保持且余量足够，才可精确恢复两个旧源/旧manifest并至多一次受管app加载；**本轮未实际回退**。此回退没有新Run schema或数据迁移；不能用于回退未来完整73源架构。以后须以本次manifest为基线重建候选，旧失败publish/preflight不能重复执行。

A03本次原生取消分类缺口已实现/验证，legacy传输切片已部署；root Run/command同状态仅本地。完整Run发布闭包、取消aware回退目标绑定/真实停写、队列/保留/跨库/SDK实际退出、A11独立任务质量门禁及其他11项验收仍待。保留检索/Jev先审、新真实载荷与预算、地图安全控制台/自然人实测依赖；不宣称整体完成或实测收益，automation ACTIVE。
