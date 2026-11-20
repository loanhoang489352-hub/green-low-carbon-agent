# 第二十五轮：本轮final公共快照与state CAS同事务

2026-11-02，Asia/Shanghai。承接[设计](../design/agent-public-plan-snapshot-loop25.md)、loop24及[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，53新增专项/260相关、独立复查及actual-release累计候选通过；未部署，A03/A09及11项未整体完成。** 当前会话原执行器持续工作；独立审查仅定向只读/合成复现，没有重叠全套或第二架构执行。

## 实际实现

handler在本轮finalize仅对有model的城市日程设置私有final标记，core把最终model放入state后才显式save(final_public_plan=True)。普通输入/导航/其他领域/旧适配器默认不写final快照，旧三参数save保留。新严格bool标记要求guarded StateSnapshot和同Run/journal。Run.start幂等增agent_public_plan_snapshots表，state CAS与原guarded receipt之后，在同conn从已序列化且已写入DB的state/revision构建并插入快照，验证owner/task/Run仍running、路径及实际DB一致，并在提交前检查停止；不调用第二_connection或executescript。错误/冲突/停止仅回滚该次final state/receipt/snapshot，既有输入与采集保留。

稳定ID为Run+travel/final_public，Run唯一，不用task/version冒充唯一生成标识；整体hash绑定snapshot/run/task/version/revision及canonical payload。只保留最终公共点/原相邻道路、固定未完成状态/覆盖、原日时间及点核验时间，无查询时间则不补now。提取共享public_leg保持loop23旧canonical/hash；confirmed直接public_point而不编码新查询。原查询/地址/URL/步骤/私人起终点/GPS/画像/Wiki/原说明及碳总量不复制。

本轮当前task/version采集refs有界另列，严格旧hash/字节校验，最终item仅按同日精确公共值匹配链接原ID；修订后位置可不同，原采集position/signature保留。被排除lookup refs不必支持某个final item，缓存/confirmed无本轮匹配则为空，不虚构查询。90天/8点/4段、snapshot payload≤1MiB、采集原32条/256KiB单条/1MiB合计，无截断几何；无点、0/0、空日、固定缺头降级、未知计数及显式未完成字段均保守partial/no_public_evidence。

owner/cid/run只读重开使用mode=ro/query_only，缺库/旧表/未知/foreign统一None，无初始化/DDL/归档/回放。校验稳定ID、canonical/hash、guarded receipt、冻结采集hash与精确值链接，超payload SQL先NULL。明确stage=state_committed、response_delivery=unknown，Run失败/取消/中断不删除之前已提交快照，也不称浏览器已收到。没有新增API/UI或自动恢复，不称完整PlanArtifact或完整计划版本比较。

## 验证与真实失败

- 修前实际正常城市与后续编辑两项都因缺不可变快照端口失败；初实现2通过。
- 独立codec审查保存3个直接合同P2反例：完整2点1路追加unresolved/unloaded_place/unloaded_leg而raw计数未变时误complete。先补设计后纳入每日日未完成字段判定，正式回归通过。未证明正常应用生成该矛盾shape，不包装为线上故障。
- 首36项35通过1夹具预期错误：带command_id的STM保存失败按原合同CommandUnavailable，而测试误期望无命令partial。冻结旧测试/失败XML，分开覆盖无命令partial与带命令failed/原异常，产品完成状态未改；随后52项全部通过。
- 最终扩展包括原子rollback/receipt忽略、提交中cancel/deadline原停止、旧快照/同Run重复final冲突、已序列化state防内存变更、隐私与原时间/几何、原确认/重放/导航/修订引用、旧schema/只读无DDL、坏hash/ref/receipt/大小，以及冻结旧codec两类hash精确兼容。深嵌套坏JSON为通过的错误处理正控制，不记作失败或修复。
- 真实子进程在final CAS后、STM/Run终态前退出：running快照可重开，原owner退出证明归档interrupted后相同hash/公共数据保留，delivery仍unknown；没有重放/模型/provider调用。只终止该测试创建的子进程，租约/DB/账号均隔离。
- 独立审查曾因平台用量中断，保留实际范围；正常恢复后投影/旧codec最终13项与事务/reader最终6项分别通过，测试前后来源SHA一致。初4事务结果包含在6项，不累计为10；是定向AI复查，不是人类质量或完整安全审计。
- 主执行器用原独立codec测试文件重跑3个显式未完成反例，修后3通过；与正式3项重叠，不新增累计覆盖。53新增专项已纳260相关全部通过，控制台39.26秒、1既有utcnow警告；含真实子进程终止/退出证明/重开，以及有无命令保存失败的原契约。

最终actual-release候选**44源文件（26新增，含2离线evaluation模块）/65测试模块1739项=1735通过、4跳过、0失败**，控制台242.09秒，76条既有utcnow弃用警告保留。新增专项53项，loop新增累计909，不累计重跑；最终53专项XML从同一累计候选精确提取。8类39foundation通过，11model/10tool admission、65受控transport，contract_passed=true但release_eligible=false。

原release仍20261013-002655-93aa2b。工作区/候选44源、原release44目标SHA及5冻结输入与loop24一致，其余38前轮源保持。所有账号/SQLite/STM/子进程隔离、受控provider/网络守卫，无真实服务或旧4次复用。旧codec作为候选内精确测试fixture复制，单独校验冻结SHA，不当生产源码或扩包其他dirty。前端未改，无新UI流程，不重复无关UI验证；两次候选耗时差异不宣称性能或自然人收益。

命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_public_plan_snapshot_loop25.py -q --tb=short --junitxml=.dev-run/architecture-loop25/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_snapshot_loop25.py -q --tb=short --junitxml=.dev-run/architecture-loop25/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_snapshot_loop25.py::test_process_exit_after_final_cas_preserves_snapshot_before_response_or_run_terminal -q --tb=short --junitxml=.dev-run/architecture-loop25/process-exit-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_snapshot_loop25.py tests/test_public_observations_loop23.py tests/test_observation_comparison_loop24.py tests/test_state_versioning_loop4.py tests/test_run_journal_loop5.py tests/test_itinerary_revision_loop20.py -q --tb=short --junitxml=.dev-run/architecture-loop25/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop25/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop25/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop25/archive_evidence.py
```

修前/初验/扩展是在当时源码/测试集合运行，不能用当前已扩展文件冒充修前。正常限定escalation用于Windows localhost/asyncio及测试自建子进程，未绕过自动审批。证据：[结果](evidence/architecture-loop25/cycle25-result.json)、[累计XML](evidence/architecture-loop25/candidate-tests.xml)、[53专项提取](evidence/architecture-loop25/final-new-tests.xml)、[260相关](evidence/architecture-loop25/related-tests.xml)、[修前2失败](evidence/architecture-loop25/before-tests.xml)、[初扩展夹具失败](evidence/architecture-loop25/expanded-first-tests.xml)、[原codec3失败](evidence/architecture-loop25/review/codec/public-coverage-before.xml)、[原codec3修后](evidence/architecture-loop25/review/codec/public-coverage-after.xml)、[真实进程退出](evidence/architecture-loop25/process-exit-tests.xml)、[事务/reader窄审](evidence/architecture-loop25/review/transactions-reader-review.md)、[纯投影窄审](evidence/architecture-loop25/projection-review/post-fix-review.md)、[源SHA](evidence/architecture-loop25/candidate-sources.json)、[限定差异](evidence/architecture-loop25/candidate.diff)、[任务gate](evidence/architecture-loop25/task-gate-report.json)、[证据hash](evidence/architecture-loop25/evidence-sha256.json)。

## 未部署、回退及下一步

未部署/迁移生产/重启，greenagent.top/data-prod/8001/命名隧道/网络与受管限制保持；模型/Jev/检索/排序/预算及前端不改。回退恢复5冻结来源并停用新投影/接线，保留新表/Run/观测/用户记录，不删除以释放自动重试。

完整PlanArtifact/Decision/profile/wiki revision、统一各视图、完整计划比较、交付/跨库关联、有效期/显式恢复/保留删除仍待；其他领域与完整门禁/限定发布、既有auth/家庭异常延迟、独立质量和真实人测量不冒称完成。KB K1–K4已批准范围可准备，未批标签/模型/阈值/真实服务/发布仍按表先审。11项未完成，心跳ACTIVE。
