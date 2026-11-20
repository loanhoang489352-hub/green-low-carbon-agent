# 第二十三轮：有界公共观测持久化

2026-11-01开始，2026-11-02（Asia/Shanghai）收口。承接[设计](../design/agent-public-observations-loop23.md)及[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，66项新增/相关与累计限定候选及独立窄复查通过；未部署，A03/A09及11项未整体完成。** 当前会话承接原执行器；协作者只读检查/合成最小复现，没有第二套架构改造或重叠全套回归。

## 实际实现

原task-state SQLite附加agent_run_observations，保存已完成公共点/相邻道路及固定lookup状态。新增on_evidence端口，在provider降级try外立即保存规范化证据，下一请求取消或真实进程退出后仍可重开读取。稳定逻辑ID、整个run/task/version/day/position/input_signature/payload绑定hash，同key同值幂等，不同值冲突；BEGIN IMMEDIATE中校验原running owner及当前owned active travel task/version，提交前后检查相同Run与停止原因。

只投影公共ID/名称/城市行政码/gcj02坐标/固定来源和原核验时间，道路保留原polyline及分段，不拼新段。不存requested_name/address/URL/步骤/密钥/私人定位/画像/Wiki或自由异常文字。非点结果仅固定状态和候选数，lookup_status不冒充HTTP次数。每Run32条、单payload256KiB、总payload1MiB（UTF-8，不含元数据/SQLite页索引），拒绝超限，不截断后假报verified。

owner/cid/run限定reader用mode=ro/query_only，不初始化agent、不执行DDL；旧表/缺库兼容，坏schema/JSON/hash/绑定固定拒绝。整日缓存、已确认点、内部修订第二execute及命令重放不伪造新查询。现有任务state/revision/receipt不因观测插入改变。这里只完成公共规范观测持久化，不接自动恢复/复用/恢复UI或完整PlanArtifact。

## 真实失败与修复

- 修前正常成功与首点后取消两项反例均失败：没有持久化观测。初实现后两项通过。
- 首轮48项扩展47通过、1夹具错误：把MAX_RECORDS改为1后，reader仍默认查询32；冻结原测试，断言显式limit=1，不放宽产品查询上限。随后59项通过。
- 第一位独立审查者实际复现两个P2：子预算停止的not_loaded道路误发证据回调；既有provider_rate_limited不在固定枚举。先补设计，再只对verified/unavailable道路回调、补已有固定限流状态。新增强入口回归验证partial及已完成证据保持，61项通过。
- 第一位协作者因服务用量限制中断后，第二位只读窄审接续，独立复现父deadline提交前RuntimeLimit被证据端口包装为存储故障。先补设计，再原样传播RuntimeLimit/RunScopeError/StateConflict；真实存储错误仍标journal_incomplete。JobCancelled继承BaseException本来正确穿透，不声称修了不存在的取消吞错。
- 新增取消测试首次pytest.raises与activate_run嵌套顺序错误，导致退出checkpoint又抛取消；原测试与失败XML保留，调整上下文顺序后相关148项通过。没有改产品取消合同绿化测试。
- 第二位独立审查者在城市别名修复前的4源SHA下，重跑原道路停止、QPS和父deadline反例：3通过；只读核对owner/version/终态、只读无DDL、hash/规范化、缓存/修订边界。随后独立复现下列确认兼容缺陷，旧3项报告/来源/hash保留为first-post-fix-*，不覆盖原始记录。
- 首次actual-release累计1644项=1635通过、5失败、4跳过，514.43秒；4个既有候选确认流程因同一城市别名误判失败，另1个foundation gate是缺该case的下游失败。独立旧用例及纯schema核对确认根因，另补两方向修前2真失败。先补设计，再复用既有_city比较同城、保留两端原文本/来源时间与各自行政码验证，增加异城负例。旧5项断言不改；首次整套来源/diff/XML/console/观测留在first-candidate，最终用全新candidate-final目录重建，避免前次临时状态污染。
- 城市别名修复后，66新专项+9基础任务测试+3既有确认流程共78项通过。独立审查者按最终4源SHA重跑前三反例与既有stale_selection共4通过，未发现额外可复现问题；只作定向AI复查，不冒充完整安全或人类质量审查。

## 验证与证据状态

最终actual-release `20261013-002655-93aa2b` 叠加**42源文件（24新增，含2离线evaluation模块）/63测试模块1647项=1643通过、4跳过、0失败**；控制台492.88秒，76条既有utcnow弃用警告保留。新增专项66项，loop新增累计817，不累计重跑；最终专项XML从同一累计候选精确提取，非另一次执行。此前相关148项通过，修后78项及独立4项通过。8类39基础合同通过，11次model admission/10次tool admission/65次受控transport，contract_passed=true但release_eligible=false。

三个本轮既有来源冻结SHA与loop22候选一致，其余38源保持；最终工作区/候选42源及原release42目标SHA核对，首次5失败候选至最终仅observations.py应用源码变更，其余41源保持，新增3个别名/异城用例。无生产资料复制，所有账号/SQLite/STM/租约和子进程均隔离，受控provider与socket守卫，不发真实模型/地图请求。正常限定escalation用于Windows localhost/asyncio回环和自建测试进程，未绕过自动审批。前端未改，无新增UI流程，不重复无关UI验证。

实际命令及各失败XML保留于 `.dev-run/architecture-loop23/`：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_public_observations_loop23.py -q --tb=short --junitxml=.dev-run/architecture-loop23/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_observations_loop23.py -q --tb=short --junitxml=.dev-run/architecture-loop23/expanded-final-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_observations_loop23.py::test_evidence_port_preserves_precommit_cancellation_and_prior_record tests/test_run_journal_loop5.py tests/test_itinerary_revision_loop20.py tests/test_run_interruption_loop21.py tests/test_claim_recovery_race_loop22.py -q --tb=short --junitxml=.dev-run/architecture-loop23/related-first-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop23/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop23/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop23/archive_evidence.py
```

修前/初始/扩展命令在当时冻结源码及当时测试集合执行，不应拿当前已扩展文件重跑冒充历史结果。独立三个反例来源与前后XML/hash另存review目录。最终专项可由同一累计候选XML精确提取，避免把重复跑的用例加算为新覆盖。

归档：[结果](evidence/architecture-loop23/cycle23-result.json)、[最终累计XML](evidence/architecture-loop23/candidate-tests.xml)、[66专项提取](evidence/architecture-loop23/final-new-tests.xml)、[78相关](evidence/architecture-loop23/confirmed-final-tests.xml)、[148相关](evidence/architecture-loop23/related-first-tests.xml)、[首次5失败](evidence/architecture-loop23/first-candidate/candidate-tests.xml)、[源SHA](evidence/architecture-loop23/candidate-sources.json)、[限定差异](evidence/architecture-loop23/candidate.diff)、[任务gate](evidence/architecture-loop23/task-gate-report.json)、[独立最终窄审](evidence/architecture-loop23/review/post-fix-review.md)、[独立4反例](evidence/architecture-loop23/review/post-fix-four-tests.xml)、[证据hash](evidence/architecture-loop23/evidence-sha256.json)。首次耗时仅作观测存档，不据两次总时长差异宣称性能改进；既有异常延迟仍未定位。

## 未部署、回退及下一步

没有生产迁移/发布/重启/新真实provider或旧4次额度复用。greenagent.top、data-prod、8001、命名隧道、网络与受管重启限制保持；其他dirty不扩包，前端未改。回退仅恢复冻结的三个来源并停用新增模块接线，保留新表及已保存观测/Run/命令，不删除业务记录以释放自动重试。

后续仍需完整版本产物与观测关联、显式新轮恢复的权限/输入hash/有效期/预算合同、保留/账户删除联动、跨库协调及其他领域。KB K1–K4已批准范围内准备继续，20题标签/扩展轴/模型/验收阈值/真实请求/发布仍分别表格先审；本轮工程回归不代表知识质量或自然人收益。旧auth/家庭模型前异常延迟、完整受管门禁与限定发布仍待，11项未完成，automation保持ACTIVE。
