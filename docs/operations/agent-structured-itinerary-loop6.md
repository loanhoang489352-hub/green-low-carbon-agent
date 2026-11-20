# Loop第六轮：结构化日程候选与展示文本分离

心跳：2026-10-31T16:20:06.968Z，实施日期2026-11-01（Asia/Shanghai）。承接前五轮真实进度，先写[本轮设计](../design/agent-structured-itinerary-loop6.md)。**A02结构化候选已接实际增强入口并通过隔离候选验收，未部署；11项整体尚未完成。**

## 实际实现

- 新增`agent.travel.proposal`，严格验证schema_version、日序/城市、景点名、可选停留分钟与假设；拒绝未知字段、重复JSON键、bool冒充整数、错城/越界日、日内重复别名、超点数、HTML/URL、私人位置、城市行政名、交通站点及非法分钟。模型不能提供POI ID、坐标、路线、费用、碳量或核验声明。停留分钟仅为建议，不代表已验证开放或日程可行。
- 实际日程生成指令改为JSON合同，不新增调用、不换provider/模型/参数。验证成功保存`itinerary.proposal`，从同一结构生成正文；工具直接读取结构，不再依赖其Markdown标题/箭头/地点行。受控传输同时验证了真实ResponseGenerator与最终build_chat_prompt保留JSON合同，不只验证替代生成器。
- 指定的day_stops城市与用户地点顺序优先；模型不能越出受影响日序。单日修改清除受影响候选，未改天结构及签名匹配的工具证据继续复用；整城更正清除全部旧proposal；缩短天数移除越界候选；POI确认保留候选并复用原日程，不再调用生成模型。
- 无效新JSON不会再次作为Markdown抽点或直接展示；已结构化任务收到普通文本也不静默降级。保留合法未改天/规则骨架，`proposal_error`和coverage.partial说明未完成。存储的非法proposal同样不回退文本执行；结构化缺失日计入unplanned_days，不能从随意正文补点后冒称完整。
- 旧模型Markdown与历史暂保legacy_compatibility。旧日程单日升级时，仅对未改天已有day_suggestions作一次有界转换，明确`proposal_legacy_days`/mixed_structured；转换不能满足新合同则拒绝，不静默截掉用户地点。新历史白名单保留proposal_format/unplanned_days，原地图/方案/分段/确认历史继续兼容。
- 名称和假设的Markdown显示转义标记，说明字段不能生成活动图片/链接，执行结构保留原值；补充独立投影专项后纳入最终候选。

此轮没有观察后模型修订循环、稳定PlanArtifact或完整旅行可行性求解。地图路线/碳值仍来自已有工具及确定性计算；不能把结构通过当作预约、天气、门到门或实际减排验证。A02仅部分实现，legacy退出和统一修订合同待后续。

## 验证与失败留痕

新增`tests/test_structured_itinerary_loop6.py`展开61项：JSON与代码块、严格反例/重复键/预算、城市和指定顺序、结构执行禁止调用两种Markdown解析器、缺失日/坏存储不回退、增强持久化与历史、真实生成器/最终prompt/受控transport、Markdown投影转义、第二天修改复用首日、整城更正、旧历史升级、确认不重生成、缩短天数、无效首轮不查询公共地点。

首轮59项中58通过1失败：测试误写双重城市前缀“苏州市苏州博物馆”，与既有单前缀匹配规则不符。修正合成fixture为“苏州博物馆(本馆)”，没有放宽生产别名规则；原失败XML保留。随后新增组合与既有修改回归102通过，另真实生成器/最终prompt专项1通过。之前legacy地图/体验组合66通过。这些重跑不与最终组合累加。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_structured_itinerary_loop6.py tests/test_itinerary_followup_20261029.py tests/test_itinerary_review_regressions_20261029.py -q --junitxml=.dev-run/architecture-loop6/proposal-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop6/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop6/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop6/archive_evidence.py
```

actual-release基线独立候选累计overlay **19个应用文件、7个新增模块**（前轮15，加proposal/itinerary/state/presentation）；其他源码/web/config/plugins/knowledge_base及因子来自实际release，不复制生产data。最终34模块**839项=835通过、4跳过，0失败，121.04秒**。4跳过仍为旧1高德/3Jev真实可选项，不算通过。48条既有utcnow弃用告警保留。此前837项候选后补真实生成器/最终prompt专项，再于838项候选后补Markdown投影转义及专项，最终839项；三次结果分别保存，不能重复算成效果实验。Loop累计140项新增专项，不据此声称推荐成功率或真实节能提升。

localhost HTTP与临时子进程CAS按正常批准流程运行；生成/地图均受控，**外部真实provider请求0**，未复用旧4次额度，不外发生产资料。Schema只在隔离库创建，无生产迁移。源码/候选19项SHA一致，实际release对应目标仍等于构建前SHA。

证据：[最终结果](evidence/architecture-loop6/cycle6-result.json)、[最终XML](evidence/architecture-loop6/candidate-tests.xml)、[首轮失败](evidence/architecture-loop6/proposal-initial.xml)、[新增组合](evidence/architecture-loop6/proposal-tests.xml)、[真实生成器受控传输](evidence/architecture-loop6/prompt-transport.xml)、[候选SHA](evidence/architecture-loop6/candidate-sources.json)、[diff](evidence/architecture-loop6/candidate.diff)、[测试模块](evidence/architecture-loop6/test-modules.json)、[证据SHA](evidence/architecture-loop6/evidence-sha256.json)。

## 发布、回退与下一步

**未部署、未重启、未改生产库/配置/域名/隧道或网络。** 当前线上仍为此前已验收的实际release修复，不把这19文件候选标为已上线。保留受管监督器剩余额度，形成含幂等/产物交付和任务级门禁的阶段候选后，准备限定SHA、备份、回退再发布。

若需撤销本轮，只回退JSON指令、结构读取及proposal失效接线，保留既有legacy数据、用户消息与前轮CAS/Run表；本轮没有线上变更，不执行线上回退。没有新批准时不进行真实provider schema遵循率测试；受控通过不能替代该实测。

下一工作单元继续A03命令幂等/版本产物提交和A01统一领域执行，再补A11任务级门禁及阶段发布。A02观察后结构化修订、legacy退出与A05可行性后续接续。Jev/检索20题先审、自然人实测及真实服务新预算边界保持。心跳继续ACTIVE，无需用户当前操作，不将局部通过标为11项完成。
