# Loop第十三轮：点到点导航共同执行阶段

2026-11-01，承接UTC03:22心跳；同目标心跳合并在当前工作，没有另起执行器。先读PROJECT_MEMORY、loop合同、架构审查及台账，再写[导航迁移设计](../design/agent-route-handler-loop13.md)。**共同导航阶段已实现、相关验证通过；未部署，11项未全部完成。**

## 实际改动

- 新增`agent.travel.route_handler`，明确RouteServices/Options和每次独立Work。core导航方法从215行缩为18行，仅解析权威任务/日程分流并传递端口；不把整个agent注入handler，工具只在真正查询时构造。
- prepare/propose/execute/validate/finalize五阶段复用同Run和父预算；home/缺端点不调用工具、不消费admission、不拿GPS代替家。工具前后及写入边界检查取消/时限/范围/journal；RuntimeLimit等停止向外传播，不再被包装为普通路线服务错误。没有新增模型调用或自动revise。
- 失败/缺字段/无效观测标partial；验证起终点、方式限制、非空路线、有限非负数值、推荐归属和几何容器。非法批次不展示替代线路。合法`polyline=None`或空分段保留缺失，不画虚构道路；该合同验证结构，不证明POI身份/道路正确性或整趟旅行可行性。
- 保留现有TravelPlanningTool、方案次序、分段几何和导航。文字理由从得分说明，不再从>0.7推导“碳排最低/用时最短”；缺cycling_ok显示未知；碳差值须明确相同边界、单位、版本及参考范围，显示“情景差值”。没有改工具的评分权重、阈值或排序，也没有启用Jev新策略。
- 保留成功轮次计数及基础chat一次保存，增强入口继续由外层保存最终正文/展示快照/命令产物；迟到取消不再提交新对话。兼容保存失败明确receipt及提示，已发生的先前副作用不回滚。没有新schema。

## 验证、失败与基线差异

新增44项导航专项，使用正常隔离Schema Registry/managers/runtime；真实工具的评分与HTTP适配器用受控公共响应驱动，网络守卫仍阻止真实外联。覆盖五阶段同Run、基础/增强保存、重复命令、缺失4类、阶段取消4处、工具预算、迟到时限/直接取消/范围/journal、固定诊断5类、普通异常、10类非法观测、分段历史、3类碳口径、保存失败、实际任务失败重试、增强取消、私密起点历史省略、work隔离、JSON/SSE/jobs及独立进程导入。

初始38项通过（13.66秒）；扩展后40通过1失败（14.31秒），是新测例误把partial命令状态写成done，改为partial后41通过（14.48秒），未削弱运行合同。首次actual-release组合1158通过/3失败/4跳过（134.92秒）：旧城市/GPS3例要求原样显示工具error，与固定诊断合同冲突；保留原城市/用户/定位断言，补固定code/category、partial、无路线及不回显原载荷。

工作区相关组合58通过（23.70秒），补无几何及超大整数后60通过（23.45秒）。第二次actual-release组合1162通过/2失败/4跳过（204.68秒）：新增HTTP集成例把工作区未发布全国生命周期参考误认为release基线，因此断言所有方式都不展示差值。实际release公交/自驾同为2018北京历史情景，允许标明口径的差值；步行/骑行直接运行边界不能与其相减。修集成例的跨界负例，保留独立同/异/缺口径正反例，**不把dirty因子库/碳模块带入候选**。工具本身两边SHA相同。候选相关60项最终通过（63.28秒）；原失败XML及两种基线指纹全部保留，不把重跑相加。

最终actual-release候选**48模块1168项=1164通过、4跳过、0失败，pytest摘要332.32秒**（XML suite计时327.11秒）；75条既有utcnow弃用告警，4跳过仍为旧1高德/3Jev真实可选项。候选基于实际release+**32个src/web白名单文件、16个新增源文件**，其中2个为离线evaluation模块，验证层与运行发布层尚需分清。源码/工作区/候选32项目标SHA一致，实际release路径及目标SHA保持；新44专项使loop新增累计**397项**，重跑不累加。

既有foundation gate **8类任务/39硬条件**通过，contract_passed=true、release_eligible=false；未接入正式受管发布门禁，不放行上线。11次领域model admission、10次tool admission、65次合成transport请求，仅说明已接线合同，不是全部provider/重试或费用。8类foundation本轮没有新增导航质量标签，导航由上述44专项/既有路线回归核对。真实外部provider请求0；没有把测试时长当真实规划耗时、质量提升或节能收益。

证据：[结果](evidence/architecture-loop13/cycle13-result.json)、[最终XML](evidence/architecture-loop13/candidate-tests.xml)、[最终专项](evidence/architecture-loop13/candidate-handler-final.xml)、[首次候选失败](evidence/architecture-loop13/candidate-tests-initial.xml)、[因子假设失败](evidence/architecture-loop13/candidate-tests-basis.xml)、[两种基线指纹](evidence/architecture-loop13/baseline-factor-scope.json)、[gate](evidence/architecture-loop13/task-gate-report.json)、[观测](evidence/architecture-loop13/candidate-observations.json)、[源码SHA](evidence/architecture-loop13/candidate-sources.json)、[diff](evidence/architecture-loop13/candidate.diff)、[模块集](evidence/architecture-loop13/test-modules.json)、[提取前方法](evidence/architecture-loop13/route-handler-before.py.txt)、[证据SHA](evidence/architecture-loop13/evidence-sha256.json)。初始/中间XML和更新前旧城市测试也已归档，保留失败与修正依据。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_route_handler_loop13.py tests/test_experience_core_20261028.py -q --junitxml=.dev-run/architecture-loop13/handler-final.xml
.venv/Scripts/python.exe .dev-run/architecture-loop13/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop13/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop13/archive_evidence.py
```

## 部署、回退与下一步

**未部署、未迁移生产、未重启、未请求真实模型/地图、未读取生产用户行或复用旧4次额度。** 固定greenagent.top/data-prod/8001、实际release/隧道/网络保持。其他dirty源码、因子库/KB/config均不整包上线。前端未改，本轮不重复浏览器视觉验收；三种HTTP业务适配及既有客户端/地图回归纳入组合，不能据此称旧auth偶发超时已解决。

A01仍待观察后有限修订及通用引擎取舍；A03仍待所有provider/重试计数、跨库协调/未完成业务恢复/保留；工具内部HTTP不能强杀，本轮只检查领域admission和返回/提交。原评分仍未改，候选可行性及不同碳口径在排名中的处理留A05/先审，不能以说明修正代替排序质量验证。A11任务门禁仍不等于正式发布门禁，真实provider/独立审阅/RAG/可选引擎未完成。

下一单元优先核验城市日程候选/地图catch-all中的预算停止传播及统一预算，再有限observe/revise与完整受管发布门禁。只读已见两处admission在通用catch内，尚未用新反例验证，不把它写成已修。20题先审与自然人实测边界继续保留；心跳ACTIVE，无本轮必须用户操作。

回退只恢复本轮冻结core导航方法并撤去handler接线，不覆盖其他工作，不删除Run/任务/消息或已保存观测，无数据逆迁移。一次性extract_route.py只用于提取留痕，后续人工修正以最终SHA为准，不重复执行该脚本覆盖当前代码；候选重建用build_candidate.py。当前无线上回退动作。
