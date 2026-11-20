# Loop第十二轮：家庭节能共同执行阶段

2026-11-01，承接21:23心跳，期间同目标心跳合并到当前工作，没有另起执行器。先写[迁移与边界设计](../design/agent-energy-handler-loop12.md)再改行为。**家庭节能已接共同五阶段、同Run及写入停止合同，已实现验证；未部署，A01/A03整体仍未完成。**

## 实际改动

- 新agent.energy.handler通过明确服务端口实现prepare/propose/execute/validate/finalize；复用已有EnergyPlanner、确认画像/任务优先级、weekly排除、ContextBuilder/Wiki/历史/ContextPack、合法ID比较、卡片与报告。每次独立work，不导入core或持有整个GreenAgent。core兼容方法从**398行缩为23行**，原调用参数保持，新增直接cancel_event入口；没有第二个权威家庭聊天执行器。
- 每阶段由共同runner复查账号/会话、当前Run预算和取消；模型后、事实/计划提交及报告渲染/每次文件写入边界再次检查。仍沿用原单次有界模型参数，不启用Jev新策略，不增加模型修订。元数据记录实际五阶段与guarded_household_actions验证范围，revise明确未执行；不伪造工具调用或延长等待。
- LLMReasoner内部会捕获Exception，Adapter在本次调用的局部stop_errors保留RuntimeLimit/范围/journal停止并向上传播，reasoner即使返回fallback也不能继续保存规则方案。普通可选解释故障仍保留规则方案，只返固定ENERGY_REVIEW_UNAVAILABLE，不透传异常文本。
- 验证最终行动ID唯一、与原守卫候选同集合，每条记录不被改写且有source_ref，模型仅可改顺序。坏候选在最终计划/报告前拒绝。缺必要资料/守卫为partial；全部已做或排除形成合法空池时保留排除，partial/no_new_applicable_actions、不调模型、不凭空补措施。
- 修“只看不存”仍写报告：预览不保存事实、计划、HTML文件或持久化报告链接，保留当页受控卡片。真正写入前重新核对当前可信委托级别；开始为预览不自动升级，期间撤销保存权限停止后续写入。没有批量删除历史报告。
- 家庭prompt加入离线gate的prompt hash；正常schema夹具同时重置KG单例及默认DB，防前一个测试目录被后例使用，连接隔离守卫继续生效。

这些边界不提供跨库原子事务：原明确事实仍可能早于模型保存；取消或撤权不回滚先前事实/计划。报告渲染后取消时，已保存计划保留但不写新报告；第一份报告写完才取消时，保留该文件、不继续第二份，也不宣称完成返回。没有强杀SDK承诺。端用途基线、措施组合重叠、实测收益属于后续A06，未在本轮改公式或排序参数。

## 验证与证据

初始既有家庭/完整修复组合**44通过，9.15秒**。新增handler首轮**20通过2失败，8.99秒**：ContextBuilder引用上一用例KG单例路径，被隔离守卫阻断，未触达预期provider回调；不据此称取消/时限本身失效。修测试单例隔离后，handler与gate组合**52通过，13.18秒**；补家庭三种HTTP及合法空池后，handler/既有家庭组合**43通过，15.51秒**。首次失败XML保留，不把重跑相加。

本轮**26项新增**：handler25项（实际五阶段同Run、薄包装、blocked partial、4阶段取消、5类非法候选、模型admission/迟到deadline/直接取消、报告两处取消、preview/撤权/不升级、固定诊断、空池、家庭JSON/SSE/jobs同序、work隔离、独立进程无core导入），另有家庭prompt绑定反例1项；loop新增累计353项。

actual-release累计限定候选**31个src/web源文件、15个新增源文件（其中2个为离线evaluation模块）**；47模块**1124项=1120通过、4跳过、0失败，136.25秒**。75条既有utcnow告警（新增家庭路径增加触发次数），4跳过仍旧1高德/3Jev真实可选项。正常获准本地HTTP/独立进程测试，所有provider受控，真实外部请求0。

正常构造的8类任务/39硬条件gate继续通过；contract_passed=true、release_eligible=false。记录11次领域model admission、10次tool admission、65次合成transport请求，范围不是全部SDK/重试或实际费用；受控路径6.70秒不代表真实规划耗时。家庭JSON/SSE/jobs各自只有一次模型比较，计划/今日卡/受控家庭卡顺序一致，命令可只读恢复。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_energy_fast_response.py tests/test_energy_personalization.py tests/test_energy_llm_budget.py tests/test_complete_repair_20261031.py -q --junitxml=.dev-run/architecture-loop12/energy-initial.xml
.venv/Scripts/python.exe -m pytest tests/test_energy_handler_loop12.py tests/test_energy_fast_response.py tests/test_energy_personalization.py -q --junitxml=.dev-run/architecture-loop12/handler-qualified.xml
.venv/Scripts/python.exe .dev-run/architecture-loop12/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop12/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop12/archive_evidence.py
```

证据：[结果](evidence/architecture-loop12/cycle12-result.json)、[最终XML](evidence/architecture-loop12/candidate-tests.xml)、[首次专项失败](evidence/architecture-loop12/handler-tests-initial.xml)、[夹具修正复查](evidence/architecture-loop12/handler-recheck.xml)、[最终专项组合](evidence/architecture-loop12/handler-qualified.xml)、[任务gate](evidence/architecture-loop12/task-gate-report.json)、[实际观测](evidence/architecture-loop12/candidate-observations.json)、[SHA](evidence/architecture-loop12/candidate-sources.json)、[diff](evidence/architecture-loop12/candidate.diff)、[模块集](evidence/architecture-loop12/test-modules.json)、[迁移前方法](evidence/architecture-loop12/energy-handler-before.py.txt)、[证据SHA](evidence/architecture-loop12/evidence-sha256.json)。extract_energy.py仅是一次性提取留痕，后续人工修正以最终源码/SHA为准，不用它覆盖当前实现；重建验收候选使用build_candidate.py。

## 部署、回退和下一步

**未部署、未重启、未迁移生产库、未改greenagent.top/data-prod/8001/命名隧道/网络或线上配置。** 工作区31项目标与候选SHA一致，实际release路径和目标SHA保持；其他dirty代码/config/KB未带入。没有生产资料外发、真实模型/地图请求或旧4次额度复用。

A01还待导航和自动修订，A03还待全provider/重试预算、未完成业务恢复、跨库协调与保留治理；A11完整发布门禁/真实provider/独立审阅、旧auth偶发超时仍未完成，不能用本轮通过放行全架构。画像/Wiki/Jev对照遵守20题先审，自然人实测不编造。

下一单元继续导航共同阶段与预算/提交合同，再完整门禁和限定阶段发布。回退core薄包装与handler接线、prompt绑定更新，保留Run、状态、消息和已保存产物，无数据逆迁移；当前无需线上回退。心跳ACTIVE，无当前必须用户操作项。
