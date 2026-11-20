# Loop第七轮：共同领域阶段与城市日程处理器

心跳2026-10-31T17:23:38.026Z，日期2026-11-01（Asia/Shanghai）。按[先行设计](../design/agent-domain-handler-loop7.md)，先建立A03幂等/产物完成所需的领域finalize边界，迁移已有结构化输入的城市日程。**A01城市日程阶段已实现并通过隔离候选验收，未部署；家庭/导航及完整修订接口执行尚未迁入，A01整体未完成。**

## 实际改动

- 新`agent.domain_execution`提供DomainInvocation、DomainValidation、DomainHandler协议和run_domain，顺序执行prepare/propose/execute/validate/finalize。每个真实阶段前后复查现有RunContext的账号/会话、协作预算与取消；没有RunContext的直接领域调用仍检查显式停止事件。复用同一run_id，不新建平行Run，不写库。失败/预算到期/取消不能继续后续阶段或发布产物。
- 新`agent.travel.handler`通过state/画像/历史/生成器/碳依据/响应工厂/logger端口运行，不接收整个GreenAgent。每次创建独立work，负责合并任务、JSON/legacy候选、真实公共地点与相邻段、覆盖验证、最终说明；外层core仍按原CAS与统一STM入口保存。没有新增模型/地图调用、阈值或Jev/检索策略。
- core原城市日程方法从183行减至18行兼容包装；保留原方法名和_itinerary_model出口。候选确认、单日编辑复用、整城失效、缩短、分段地图及历史仍走同一领域实现。未设置画像管理器且模型关闭的旧直接调用夹具仍能生成规则骨架。
- 响应增加domain_execution最小元数据，仅含实际阶段、handler、公共覆盖scope、固定问题码与revision=not_requested。revise接口明确保留，当前没有自动修订策略，不调用、不伪造Trace。原真实span与工具观察继续使用。
- validate的complete只代表公共地点/相邻段覆盖；不代表含酒店/私人起点、预约/天气的完整可行行程。零证据（含旧legacy 0/0空骨架）记partial，并降低共同RunContext交付状态；新增真实增强入口及journal测试证明不会发布done。校验后停止同样拒绝新proposal state与对话提交。
- 初次独立进程验收暴露`agent/__init__.py`急切导入core及LangGraph，单独领域import仍牵入整个入口。已改为标准惰性类导出与缓存，__all__/dir及两个旧类的对象身份保持；不改变实例化逻辑。不把导入隔离称为模型耗时/推荐效果收益。

## 验证与留痕

新增`tests/test_domain_handler_loop7.py`展开28项：真实阶段顺序/同run、五个阶段逐一取消/到期/异常、跨owner/cid拒绝、partial传播、非法验证合同拒绝、独立进程导入与两个旧导出兼容、无GreenAgent端口运行、同handler跨账号线程work隔离、增强入口/journal、零证据及校验后停止不提交。外部模型和地图均为受控响应，数据库隔离。

首轮26项=25通过1失败，失败确认为包入口急切导入而非测试误判，修复并增加2个导出兼容案例；原失败XML保留。工作区新专项+RunContext+journal组合61通过（32.95秒），另两份旧直接调用/家庭兼容模块37通过（19.74秒）；先前结构化日程/地图组合66通过（21.81秒）。这些重跑不与最终组合累加。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_domain_handler_loop7.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py -q --junitxml=.dev-run/architecture-loop7/domain-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_experience_core_20261028.py tests/test_profile_context_core_20261022.py -q --junitxml=.dev-run/architecture-loop7/compatibility-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop7/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop7/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop7/archive_evidence.py
```

actual-release累计白名单候选为**22个应用文件、9个新增模块**（前轮19，加domain_execution、travel/handler及既有agent包入口）。其他源码/web/config/plugins/knowledge_base、因子沿用实际release，不复制生产data。相关37模块**904项=900通过、4跳过，0失败，145.69秒**；4跳过仍是旧1高德/3Jev真实可选项，51条既有utcnow弃用警告保留。候选新增覆盖还包含37项既有兼容测试，不算本轮新测例；Loop独立新增专项累计168项，不将通过数解释为实际推荐/节能效果。

独立Python导入/CAS、localhost HTTP按正常权限流程运行；真实provider请求0，旧4次额度不复用，无生产资料外发或生产schema迁移。22项源码/候选SHA一致，实际release目标仍等于构建前SHA。

证据：[结构性结果](evidence/architecture-loop7/cycle7-result.json)、[最终候选XML](evidence/architecture-loop7/candidate-tests.xml)、[首轮失败](evidence/architecture-loop7/domain-initial.xml)、[新增组合](evidence/architecture-loop7/domain-tests.xml)、[旧入口兼容](evidence/architecture-loop7/compatibility-tests.xml)、[源SHA](evidence/architecture-loop7/candidate-sources.json)、[diff](evidence/architecture-loop7/candidate.diff)、[原城市日程方法](evidence/architecture-loop7/itinerary-original.txt)、[证据SHA](evidence/architecture-loop7/evidence-sha256.json)。迁移脚本仅为本轮操作留痕，不对已迁移方法重复执行。

## 发布、回退及下一步

**未部署、未重启、未改生产库、域名、隧道、网络或配置。** 当前线上仍为之前已发布修复。共同阶段/当前城市日程候选不等于全部领域已统一，revise声明也不等于已经启用观察后修订。

回退core城市日程薄包装、新runner/handler和包入口惰性导出即可回到第六轮候选；保持前轮JSON状态及Run/CAS/journal、新消息，不删除用户数据。本轮无线上改动，不执行线上回退。

下一单元在显式finalize边界上实施A03最小命令幂等/产物完成，再迁移剩余A01领域、补A11任务级门禁，形成可限定发布的阶段候选；不等同于此刻发布全部22文件。授权范围内发布前仍需限定SHA、备份、回退及受管操作。新真实模型遵循验收须另明载荷/预算；Jev/检索20题先审与自然人实测边界保持，继续其他独立工作。心跳ACTIVE，无当前必须用户输入项。
