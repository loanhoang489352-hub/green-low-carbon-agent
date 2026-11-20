# 第二十一轮：所有者退出证明与中断归档

2026-11-01，承接[设计](../design/agent-run-interruption-loop21.md)、[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现、38项新增专项、累计限定候选及UI回归通过；未部署，A03及11项未完成。** 本轮与重叠心跳合并执行，未启动第二个架构执行器。

## 实际改动与语义

- 新`agent.run_ownership`用本机临时目录普通文件及非继承OS非阻塞锁证明进程是否仍持有lease。正常32hex随机epoch共用进程FD，至多128个强引用；进程退出由OS释放，单Run结束不释放，防止迟到SDK/worker结果仍可运行时被当作死亡。host/epoch仅hash及固定协议头，不存用户或任务；不凭PID、年龄或epoch变化猜死亡。非32hex legacy epoch没有证明，不自动归档。
- 增量幂等`agent_run_owners`注册表，仅拿锁后记录协议/host/lease key；注册失败阻止新Run/命令准入。禁止接管已有同epoch文件，核对持有FD与当前文件身份；目录/文件链接、缺文件、坏header、权限/host差异或未知协议都不产生死亡证明。临时文件清理会降低为unknown，不能凭文件消失声称退出；本单元不删锁文件或生产资料。
- Run.start有界核对同账户/会话至多20条旧running，仅注册且同机lease可取得锁、头验证通过时，在同事务把run及同run/owner/cid的claimed命令归档interrupted/OWNER_EXITED。共享同epoch证明锁持有到事务完成；并发只有一个归档赢家。保存的steps/budget/同库state receipts及state内容不改，未完成步骤仍保持原状态，不伪造完成。晚到step/finish/state receipt仍由原running谓词拒绝。
- 重复同指纹command claim可核对该旧命令（含未绑定run），归档后仍不更换claim token或重执行业务；不同指纹保持冲突。已完成/partial且hash与原STM标记有效的结果，原owner退出后仍按旧合同读取，不降级。没有盲目重放、自动续跑、跨库回滚或预算重置。
- command GET仍mode=ro/query_only、不建schema/agent、不写归档或回执。已证实退出只读投影interrupted及archived=false；写路径归档后archived=true。返回固定最后已保存阶段、至多1024条步骤/receipt计数及明确query limit，保留身份隔离，无epoch/token/路径/原始标签或异常外泄。legacy或未知证明仍pending。页面只说明中断、查看已保存历史及明确新请求，不自动POST旧请求。

## 验证与失败记录

冻结修前run_journal/commands/web三个来源SHA，两个真实反例均失败：真实子进程写claimed/running后退出仍pending；新Run不能归档旧Run。首实现39相关通过，15新专项通过，31新增+83相关114通过。扩展38专项首次36通过2夹具失败：误给add_message传user_id、GET handler误传第二参；冻结失败原件后按现有add_messages/GET接口修正，产品接口不放宽，最终38通过。

新专项验证真实子进程存活/退出/被终止、同进程锁、非继承FD/跨库复用、坏/缺/未知/权限/host证明保守拒绝、无绑定claim、活owner不归档、20条界限、并发归档、事务rollback、旧terminal不重分、有效旧结果继续可读、原state/revision/receipt保留、迟到写fence、非法上限、准入失败、GET authorizer禁止写且不启动agent/不漏隐私。测试只终止夹具创建的合成子进程，不触碰生产PID。

新Edge headless UI：绑定会话手机、未绑定手机及绑定桌面3场景通过；中断说明可见、无额外chat POST/历史自动读取、按钮不变为重试，页面无横向溢出。手机截图人工核对文本和控件布局。原UI恢复15场景通过；所有外部origin由route.abort阻断，API均合成。纯JS命令身份合同通过。

命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_run_interruption_loop21.py -q --tb=short --junitxml=.dev-run/architecture-loop21/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_run_interruption_loop21.py tests/test_run_journal_loop5.py tests/test_command_recovery_loop9.py -q --tb=short --junitxml=.dev-run/architecture-loop21/initial-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_run_interruption_loop21.py tests/test_command_receipts_loop8.py tests/test_command_recovery_loop9.py tests/test_run_journal_loop5.py -q --tb=short --junitxml=.dev-run/architecture-loop21/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_run_interruption_loop21.py -q --tb=short --junitxml=.dev-run/architecture-loop21/final-new-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop21/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop21/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop21/archive_evidence.py
node tests/command_interruption_ui_loop21.cjs
node tests/command_recovery_ui_loop9.cjs
node tests/chat_commands_contract_loop9.cjs
```

修前命令在冻结旧源码上实际运行；当前代码不应再现两个失败。Node沿用本机`C:/Users/25034/node_modules`，COMMAND_UI_ROOT指限定候选，输出分开保存；无安装下载。Windows本地HTTP/异步socketpair/浏览器子进程使用正常限定escalation，未绕过自动审批。

实际release叠加**41源文件（23新增含2离线evaluation模块）/61测试模块1558项=1554通过、4跳过、0失败**，XML suite 212.658秒，76条既有utcnow弃用警告。loop新增累计728项，不累计重跑；前轮10个运行/修订模块SHA保持，模型/检索/Jev/排序参数、配额及重试不改。合成SQLite、账号、transport隔离，不复制.env或data-prod。8类39条件foundation合同通过，11次model admission/10次tool admission/65次合成transport，contract_passed=true但release_eligible=false。41工作区/候选源码SHA一致、原release41目标SHA不变；失败/观测/SHA/diff/XML/脚本及新UI3图归档。

证据：[结果](evidence/architecture-loop21/cycle21-result.json)、[累计XML](evidence/architecture-loop21/candidate-tests.xml)、[修前2反例](evidence/architecture-loop21/before-tests.xml)、[38新专项](evidence/architecture-loop21/final-new-tests.xml)、[114相关](evidence/architecture-loop21/expanded-tests.xml)、[夹具2错误](evidence/architecture-loop21/fixture-failures.xml)、[任务gate](evidence/architecture-loop21/task-gate-report.json)、[观测](evidence/architecture-loop21/candidate-observations.json)、[源码SHA](evidence/architecture-loop21/candidate-sources.json)、[差异](evidence/architecture-loop21/candidate.diff)、[运行模块保持](evidence/architecture-loop21/unchanged-runtime-check.json)、[隔离](evidence/architecture-loop21/network-isolation.json)、[UI3场景](evidence/architecture-loop21/ui/result.json)、[旧UI15场景](evidence/architecture-loop21/ui-legacy/result.json)、[手机截图](evidence/architecture-loop21/ui/bound-mobile.png)、[证据SHA](evidence/architecture-loop21/evidence-sha256.json)。

## 未部署、限制与下一单元

未部署、未迁移生产schema、未重启、未访问真实provider/外发生产资料/复用旧4次模型额度。实际release仍`20261013-002655-93aa2b`，greenagent.top/data-prod/8001/命名隧道/网络及既有受管重启限制保持，其他dirty不打包。

只能证明本机lease不再持有，不保证某个远程请求未发生或未计费；不把lease held解释为Run有进展。临时目录清理/复制到其他主机/旧未注册epoch保持unknown；其他host、POSIX分支、受管发布、真实SDK均未实测。最多20旧running/一次，旧存活记录排在前方可延迟其后记录核对；锁文件/owner记录及跨库/观察产物保留回收尚待后续设计，不静默删除或虚称全恢复。保存步骤摘要是元数据，不等于保存完整公共地图观测；未保存结果不能续用。业务有界继续、完整artifact/evidence恢复/保留治理、其他领域、独立质量/真实服务/先审20题及自然人实测仍待，旧auth/家庭模型前异常延迟未定位。

回退只恢复本轮3个冻结源码/页面并撤销新增owner模块接线，保留owner表/interrupted记录兼容读、原Run/commands/用户状态，不能把interrupted盲改running或释放命令给自动重试。下一单元优先持久化公共观测与新轮明确恢复的版本/有效期/预算合同，再完整门禁/授权限定发布。心跳automation ACTIVE，11项未全部验收，不能关闭。
