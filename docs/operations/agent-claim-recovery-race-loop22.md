# 第二十二轮：修复命令恢复与Run绑定/完成的竞态

2026-11-01。承接[设计](../design/agent-claim-recovery-race-loop22.md)与[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现、专项/累计限定候选与独立复查通过；未部署，A03及11项未完成。** 当前会话原执行器承接心跳，协作审查仅作独立只读调查/合成最小复现，不启动第二套架构开发或全套测试。

## 真实问题与修复

独立审查发现P2正确性问题：CommandLedger.claim首事务读到claimed/unbound，旧worker可在恢复第二事务前绑定Run并退出。旧_recover_claim仍用过时run_id，造成只归档命令而Run仍running；若worker已保存合法STM并把Run完成，则原先GET可读的done结果被错误降为unavailable。

在任何行为改动前先写设计、冻结commands.py/hash，并把两个真实子进程窗口编成基线测试，**2项均失败**。本轮只改commands.py恢复方法：进入BEGIN IMMEDIATE后按user/command重读最新行，校验request_hash/claim_token/owner_epoch一致，再采用最新status/run_id/cid。done/partial及当前terminal不归档，仍running才同事务归档两表；同scope已interrupted Run可补归档claimed。缺关联/其他owner不改，身份变更固定冲突。原owner proof持有至commit、终态hash/marker、running谓词/CAS与无重放合同保持，无模型/工具/预算变化。

没有把记录改回running、换token重做、放宽产物hash或回滚用户业务。新索引/owner协议/生产schema均未改变。公共观测/完整artifact恢复与保留合同仍是下一单元，不能因本次竞态修正冒称全部恢复完成。

## 实际验证

- 修前2真实反例失败，修后2新+103相关共105通过。
- 新增23项专项通过：真实子进程用stdin屏障制造首读未绑定→第二事务前bind；running原子中断、done/partial含staged或已完成回执均可读；活owner不归档，失败/取消/冲突不覆写，当前命令terminal与token/hash/epoch/删除改变处理，同scope已interrupted补回执，触发器故障两表rollback，并发旧快照不重复/丢绑定，其他cid/epoch不改。
- 独立协作审查者在全新隔离目录重跑自己两份原反例：running场景两表interrupted且GET正确；已完成场景修前后GET均done/receipt_pending=true、原artifact保留。复查源码SHA与当前修复核对，无新增可复现问题；不冒称完整安全审计或人类审查。
- actual-release限定候选**41源文件（23新增，含2离线evaluation模块）/62测试模块1581项=1577通过、4跳过、0失败**；控制台196.28秒，最终XML按归档记录。76条既有utcnow弃用警告保留。loop新增累计751项，不累计重跑。8类39基础合同通过，11次model admission/10次tool admission/65次合成transport；contract_passed=true但release_eligible=false。
- 本轮应用差异仅commands.py，其余40候选源SHA保持；工作区/候选41源SHA一致，原release41目标SHA不变。前端源码未改，不重复无关UI回归；上轮新3/旧15 UI证据按其原适用边界保留。所有测试账号、SQLite、STM、租约文件和子进程隔离，无真实provider/生产资料外发或旧4次复用。

命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_claim_recovery_race_loop22.py -q --tb=short --junitxml=.dev-run/architecture-loop22/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_claim_recovery_race_loop22.py tests/test_run_interruption_loop21.py tests/test_command_receipts_loop8.py tests/test_command_recovery_loop9.py -q --tb=short --junitxml=.dev-run/architecture-loop22/initial-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_claim_recovery_race_loop22.py -q --tb=short --junitxml=.dev-run/architecture-loop22/expanded-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop22/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop22/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop22/archive_evidence.py
```

修前命令在冻结旧源码实际运行，当前源码不应重现失败。独立review下reproduce与verify_fixed脚本、原结果/修后结果及hash一起保留；不在旧DB原地重跑导致重复claim。Windows localhost/asyncio及合成子进程回归使用正常限定escalation，未绕过自动审批。

证据：[实际结果](evidence/architecture-loop22/cycle22-result.json)、[累计XML](evidence/architecture-loop22/candidate-tests.xml)、[修前2失败](evidence/architecture-loop22/before-tests.xml)、[23专项](evidence/architecture-loop22/expanded-tests.xml)、[105相关](evidence/architecture-loop22/initial-tests.xml)、[独立发现](evidence/architecture-loop22/review/findings.md)、[独立复查](evidence/architecture-loop22/review/post-fix-review.md)、[source SHA](evidence/architecture-loop22/candidate-sources.json)、[diff](evidence/architecture-loop22/candidate.diff)、[任务gate](evidence/architecture-loop22/task-gate-report.json)、[隔离](evidence/architecture-loop22/network-isolation.json)、[证据hash](evidence/architecture-loop22/evidence-sha256.json)。

## 用户审批补充

用户要求需审批部分以表格收集，已建立[K0–K4审批表](../design/kb-approval-table-2026-11-01.md)，在本聊天展示K1–K4后明确答复“全部都接受”。[审批结果](kb-approval-results-2026-11-01.md)记录了公共语料分开冻结、按族60/20/20、首轮收窄切块/召回/原融合vsRRF及本地预算上限，已有质量优先不重复审批。模型/标签/发布阈值/真实请求和上线仍独立待审。完整空间保持执行禁用，已批准范围单列phase1，不默默扩到其他搜索轴；面板同步批准状态并离线验证，不运行质量实验或参数搜索。

## 未部署、回退与下一步

未部署、未重启、未迁移生产schema，actual-release仍`20261013-002655-93aa2b`；greenagent.top/data-prod/8001/命名隧道/网络及既有受管重启限制保持，其他dirty不扩包。回退仅恢复冻结的本轮commands.py，保留原Run/命令/owner/用户记录；不可释放旧命令自动重试。

下一单元继续公共观测/版本产物持久化与明确新轮恢复的有效期/权限/预算合同、保留/跨库及完整门禁。知识库已批准K1–K4可继续隔离准备，但20题标签与其复核/合并仍待，不能把本轮工程测试当知识质量成绩。旧auth/家庭模型前异常延迟、其他领域/真实服务/独立质量/实测仍待，11项未完成，automation继续ACTIVE。
