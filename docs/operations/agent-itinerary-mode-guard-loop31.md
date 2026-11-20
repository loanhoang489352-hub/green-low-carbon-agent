# 第三十一轮：城市相邻公共路段的交通方式守卫

2026-11-02，Asia/Shanghai。承接第三十轮，[设计先行](../design/agent-itinerary-mode-guard-loop31.md)，推进A05首个有限切片并补A04解释；11项均未整体完成。当前状态：**已设计、已实现、隔离验证通过、未部署**。心跳`automation`继续ACTIVE。

## 实际行为与边界

新增`travel/mode_constraint.py`，复用原RouteHandler的四类方式集合，严格接受all/transit/cycling/walking/driving，不增加模型、评分、阈值、画像字段或参数。RouteHandler只改为引用共享集合，原整批验证器所有函数/类AST保持。城市_route先做原几何/距离/时长验证，再按保存mode保留候选，随后使用原推荐逻辑；原序、数值、坐标、碳说明不变。合法几何候选全部不合方式时返回unavailable/MODE_ROUTE_UNAVAILABLE，不改用其他方式或追加查询。沿原公共leg容量8，不静默截断。

每次新查询增加有界mode_filter：实际mode、几何校验后候选数、原位置、保留位置、排除的固定type；未知自由文字记unsupported，不复制provider正文、坐标、画像或私密上下文。它是结果筛选记录，不等于完整证据产物。

旧日缓存只有每条verified路均合当前mode才可复用；合法旧日逐值、原时间保持，不发新采集。不合则沿原有界执行重新查询。显式补路在查任一缺路之前，复核所有旧verified公共leg与冻结mode；不合或坏mode拒绝来源，保留旧快照，不重写旧证据。合法旧点路继续复用，新缺路走共同_route。

ItineraryHandler.finalize在原正文和response/command增加mode_execution，绑定实际task/version（可用时），作用范围明确为公共相邻路段。非all只称当前任务保存的方式；默认all称default_or_unrestricted，不因旧provided标记升级为用户确认。正常、改方式、候选确认、日改、显式补路共用finalize。通勤/家庭舒适/Wiki背景不升级为本次日程方式，独立受控上下文例已验证。新增说明在原命令/JSON/SSE/jobs中保持，正文按原机制保存；冷历史结构化白名单不扩。

**原TravelPlanningTool先有界采集公交、骑行、自驾、步行，再按mode筛结果，本轮保持该序列与预算。**不声称只向所选方式发请求，也不声称减少provider调用。自驾原默认推荐策略保持，可能有合法路线而无默认推荐，不新增排序。原公共observation/snapshot codec、hash与卡schema未改；旧公共hash不覆盖新增mode_filter或mode_execution，不把它们冒称已固定的完整PersonalizationDecision/PlanArtifact。

## 验证与失败留痕

完整证据：[结果及边界](evidence/architecture-loop31/cycle31-result.json)、[SHA清单](evidence/architecture-loop31/evidence-sha256.json)、[本轮差异](evidence/architecture-loop31/cycle31.diff)。

- 修前2个真实受控反例均失败：公交限制接纳并推荐更快步行；旧verified步行在公交冻结任务中补查未被拒绝。见[原失败](evidence/architecture-loop31/baseline-tests.xml)。它们不证明真实提供商发生事故。
- 新增正式26例覆盖四模式/all、顺序/值/深复制/隐私、坏mode/容量、全越界无fallback、几何先验、缓存、改方式、默认/否定/多方式、partial/原Run、重放及三个HTTP入口补路。最终相关10模块408通过，80.71秒；[相关XML](evidence/architecture-loop31/related-tests.xml)。新26例也全部在同次完整候选中通过，[提取XML](evidence/architecture-loop31/new-tests-from-candidate.xml)，不重复计数。
- 实现者窄测24/20分别通过：[模式/复用](evidence/architecture-loop31/mode-review/implementation-review.md)、[继续来源/分类兼容](evidence/architecture-loop31/continuation-review/continuation-review.md)。它们不计为独立任务质量审阅。
- 独立11项在真实候选模块路径守卫下全部通过，8.52秒：[独立报告](evidence/architecture-loop31/independent-audit/independent-review.md)、[XML](evidence/architecture-loop31/independent-audit/candidate-tests.xml)。对冻结旧_route的transit/walking/all使用同受控transport，原四类采集序列及除mode_filter外整个返回字典一致。10个输入前后SHA、5产品候选绑定均核对。
- actual-release累计候选**54源文件（32新增，含2离线evaluation）/71测试模块/1938项：1934通过、4跳过、94既有弃用警告，279.14秒**；[完整XML](evidence/architecture-loop31/candidate-tests.xml)。loop累计新增1108专项。四冻结输入与上轮一致，其他49来源SHA保持；限定函数/共享import/原分类迁移以外AST一致，[限定核对](evidence/architecture-loop31/compatibility-check.json)。其他dirty政策、因子、模型/网络配置不纳入。
- [foundation门禁](evidence/architecture-loop31/task-gate-report.json)8类39硬条件通过；11模型admission、10工具admission、65受控传输。contract_passed=true，**release_eligible=false**，不能由pytest数推导独立语义质量或自然人收益。

主执行命令：

```text
.venv/Scripts/python.exe -m pytest tests/test_itinerary_mode_guard_loop31.py tests/test_route_handler_loop13.py tests/test_road_continuation_loop29.py tests/test_itinerary_journey_20261029.py tests/test_itinerary_map_entry_20261029.py tests/test_itinerary_followup_20261029.py tests/test_structured_itinerary_loop6.py tests/test_itinerary_revision_loop20.py tests/test_public_plan_snapshot_loop25.py tests/test_public_observations_loop23.py -q --junitxml=.dev-run/architecture-loop31/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop31/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop31/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop31/run_candidate.py
```

完整候选仅运行一次；相关本机HTTP/子进程及完整套沿正常自动审批执行，无拒绝或绕过。模型/地图全部受控响应，连接守卫和合成DB/账号隔离，无新外部真实请求，不复用旧4次额度。

测试修正原始结果全部保留：根测试cache导入误写导致26个setup error，改为agent.cache；接着21过5败是误认为mode限制底层采集，核实旧代码后仅改断言为原四类序列；随后25过1败是整体personalization对比忽略原command.replayed标志，仅改测试保留原重放语义。独立首9过2败为默认all模型合法省略route_preferences而夹具直接索引，改get/setdefault后原两例过，再候选同11例全过。没有为绿化测试改provider预算/排序或填伪字段。

独立执行者在平台用量限制时中断，提示本地21:17后重试；当前会话在该时点后正常恢复，沿原模型/配置完成。已启动完整套的落盘1934通过结果直接接续，未因中断重复执行或标完成，也未切模型绕过限制。

## 发布、回退与未完成

没有部署、生产schema迁移或受管重启；实际release仍`20261013-002655-93aa2b`，greenagent.top、data-prod、8001、命名隧道和网络不变。当前只形成限定候选与源码/验证证据；完整发布资格依赖尚未满足，不消耗剩余重启授权，不将测试候选作为已发布证据。

回退只恢复本轮冻结的journey/handler/road_continuation/route_handler并停用新增mode_constraint及本轮测试接线，保留其他dirty工作、现有任务/Run/观测/快照/命令和消息，不删除新数据或盲目重放。生产未改，无线上回退动作。

A05日期/时段、全天步行与换乘、天气、开放预约、门到门、替代修订仍待；A04逐字段事实/画像/Wiki版本和token预算、A06端用途/组合重叠、A09完整版本产物/各视图/跨库交付、A10可比自然人基线复测、A11独立质量与真实provider/可选引擎/受管发布也未完成。旧auth超时和家庭pre-model异常延迟不因本轮通过而称已修。检索/Jev标签/新模型/阈值/排序仍按用户先审；后续真实服务另列载荷与预算。下一轮在这些依赖内选择可独立验收的执行或领域切片，11项及心跳保持未完成。
