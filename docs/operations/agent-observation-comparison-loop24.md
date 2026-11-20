# 第二十四轮：有界只读公共观测比较

2026-11-02，Asia/Shanghai。承接[设计](../design/agent-observation-comparison-loop24.md)、loop23及[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现、39专项/123相关、独立4项及actual-release累计候选通过；未部署，A03/A09及11项未整体完成。** 本会话唯一架构执行器继续工作，协作者仅只读审查/定向复现，没有重叠全套执行。

## 范围与实现

独立审查确认观测是按新查询增量保存，缓存/确认点/内部修订可能不写新记录；修订还会重编号/改变最终签名。task.version不是产物唯一键，state多次CAS且早于STM/命令结果保存。因此本轮明确只做“已采集公共观测比较”，不声称完成完整PlanArtifact、计划增删比较、交付或自动恢复。

RunJournal增加compare_observations入口及独立纯比较/只读模块。两侧Run必须同owner/cid，任一未知或foreign统一None，不返回另侧摘要。mode=ro/query_only的一次事务读取两侧Run及全部有界观测；缺库/旧表不创建/migrate、不初始化agent/store，不归档owner或重放。每侧32条、单payload256KiB/总payload1MiB，UTF-8计数；SQL最多2*MAX_RECORDS+1条，无原始行排序，超payload先在SQL变NULL，不物化为Python巨串。坏schema/JSON/hash/稳定ID、超条/超字节固定错误，无截断比较。

每侧绑定从全部记录提取，空侧not_observed、混合task/version明确mixed_task_bindings、不同task不对齐。按原采集kind/day/position显示，缺侧只为not_observed，双侧明确input_signature_equal/different_inputs及canonical序列化payload_equal，保留原来源时间/道路分段。相同Run自比较对象独立；只返既有规范公共证据，不新增原查询/地址/URL/私人定位/owner_epoch/token/path。running/partial/interrupted等是原Run状态，不推断业务完成、有效期或方案删除。

仅改run_journal新增方法并新增比较模块，其他41前轮源SHA保持，整个旧journal模块AST除新增方法外保持；无schema/API路由/UI/模型/排序/检索/Jev/预算变化。

## 实际验证与失败

- 修前两个真实隔离反例：正常持久化两Run及实际日程导航缓存后，没有比较接口；2项均因缺端口失败。初实现2通过。
- 独立审查实际复现1个P2：Python字典相等把canonical JSON的120.0与120误报相等。先补设计、再比较canonical(payload)文本，不比较含Run绑定的整记录hash。原独立失败保留，修后原例通过；不修改原数值、签名或来源时间。
- 首36项35通过1夹具失败，追加3条实际确认/修订/子进程路径的39项中同夹具又失败。默认DELETE下reader锁挡writer commit，SQLite trace callback吞该异常，第二次count仍为0。冻结旧夹具，显式仅在该隔离并发测试库启用WAL，并收集callback异常，修正后39通过；产品journal_mode/事务/上限不变。
- 最终39新增专项覆盖两Run/输入/数值精确性、self对象隔离、owner/cid/未知不泄露、旧schema只读兼容、query_only/无DDL、并发一致快照、坏JSON/hash/绑定/状态、空/混合/跨任务、SQL超载荷/总字节/32全读33拒绝与逆序稳定输出。实际导航无查询、确认点不制造新观测/命令重放不重做、内部修订保留原位置与签名、独立进程不初始化agent/网络/新数据均通过。
- 123相关（本轮39+上轮公共观测66+原journal18）通过，控制台67.49秒、1既有utcnow警告。独立审查4项（数值原例/WAL同快照/SQL先NULL/全32条及self隔离）在最终2源SHA下通过；仅四项定向AI审查，不是完整人类质量或安全评估。
- 最终actual-release限定候选**43源文件（25新增，含2离线evaluation模块）/64测试模块1686项=1682通过、4跳过、0失败**，控制台513.53秒，76条既有utcnow弃用警告保留。新增39专项，loop新增累计856，不累计重跑；最终39专项XML从同一累计候选精确提取，非额外一次运行。8类39基础合同通过，11model/10tool admission、65受控transport，contract_passed=true但release_eligible=false。
- 原release仍20261013-002655-93aa2b；工作区/候选43源及原release43目标SHA核对，41前轮源及旧journal整个模块AST除新增方法外保持，没有生产资料复制。全部测试账号/SQLite/STM/租约/子进程隔离，受控provider或网络守卫，真实服务新增0，旧4次不复用。前端未改，无新增UI流程，不重复无关UI验证。

命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_observation_comparison_loop24.py -q --tb=short --junitxml=.dev-run/architecture-loop24/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_observation_comparison_loop24.py -q --tb=short --junitxml=.dev-run/architecture-loop24/expanded-final-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_observation_comparison_loop24.py tests/test_public_observations_loop23.py tests/test_run_journal_loop5.py -q --tb=short --junitxml=.dev-run/architecture-loop24/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop24/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop24/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop24/archive_evidence.py
```

修前/扩展命令在当时源码/测试集合执行，当前源码不应重现原缺端口失败。源码冻结/差异/所有真实与夹具失败/独立复查/观测及hash归档；最终新专项可从同一累计候选XML精确提取，不累计重跑。正常限定escalation仅用于Windows localhost/asyncio及测试自建子进程，不绕过自动审批。

证据：[结果](evidence/architecture-loop24/cycle24-result.json)、[累计XML](evidence/architecture-loop24/candidate-tests.xml)、[39专项提取](evidence/architecture-loop24/final-new-tests.xml)、[123相关](evidence/architecture-loop24/related-tests.xml)、[修前2失败](evidence/architecture-loop24/before-tests.xml)、[36项夹具失败](evidence/architecture-loop24/expanded-first-tests.xml)、[39项同夹具失败](evidence/architecture-loop24/expanded-tests.xml)、[独立数值原反例](evidence/architecture-loop24/review/numeric-serialization-before.xml)、[独立窄审](evidence/architecture-loop24/review/post-fix-review.md)、[独立4项](evidence/architecture-loop24/review/post-fix-four-tests.xml)、[源SHA](evidence/architecture-loop24/candidate-sources.json)、[限定差异](evidence/architecture-loop24/candidate.diff)、[既有AST/源保护](evidence/architecture-loop24/unchanged-runtime-check.json)、[任务gate](evidence/architecture-loop24/task-gate-report.json)、[证据hash](evidence/architecture-loop24/evidence-sha256.json)。测试耗时是本次观测，不据此宣称性能或自然人收益。

## 未部署、回退及下一步

未部署/迁移生产/重启/访问真实provider，greenagent.top/data-prod/8001/命名隧道/网络与受管重启限制及其他dirty保持。回退恢复本轮冻结journal并停用新增模块，不删除Run/观测/账号数据。没有新增UI流程，不重复无关UI验证。

比较只说明两个Run当时采集了什么，不表示缺记录即计划删除、最新即更好、证据未过期或运行已提交完成；对任意损坏数据库不作硬查询墙钟保证。后续先实现显式final不可变公共产物、run/task/revision与state/response/terminal关联，再谈完整计划版本比较/有效期/恢复/保留/删除/跨库。其他领域、完整门禁及限定发布、旧auth/家庭异常延迟和独立质量/真实服务/实测仍待；KB K1–K4已批准范围可准备，未批标签/模型/阈值/真实请求/发布仍逐表先审。11项未完成，automation继续ACTIVE。
