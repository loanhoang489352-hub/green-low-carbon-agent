# 第二十轮：依据地点观测修订自动日程候选

日期：2026-11-01，承接[设计](../design/agent-itinerary-revision-loop20.md)、[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现、68项新专项及累计限定候选验证通过；未部署，A01/A02及11项整体未完成。** 心跳`automation`继续ACTIVE，本轮没有重叠执行器。

## 实际改动

- 共同runner增加显式可选修订政策，只有partial校验且政策严格返回true才进入一次revise，严格`DomainRevision`返回；applied才再execute/validate一次。其他领域保持原五阶段，最终校验决定本单元partial，既有Run的partial不被清除。所有阶段沿用原Run及停止检查，不建立第二预算。
- 城市日程新增纯`travel.revision`模块。仅同owner/session/active task及version、全结构化候选、当前新鲜unmatched/无备选观测、无用户点名/明确日序地点/确认/待确认、无Wiki材料、无子预算停止且仍有核验地点时，剔除该日自动候选。编辑只允许受影响日；不删空日、不改变城市、天数或剩余顺序。缺provider、歧义、未知、legacy/mixed/错误候选均保留原流程。
- 复制并严格重验proposal，删除相关模型assumptions，再从同一观测投影当前地图。保留原坐标、来源、时间；调整当前position并拒绝旧位置按钮。仅保留现有且仍相邻的同端点道路，删除中间点产生的新相邻段保留缺失，绝不拼接道路、补坐标或碳量。共享签名函数保持原hash算法，子预算及HTTP计数不重置。
- 修订前重读任务scope/version/active_domain；后续仍由core原CAS提交。第二execute只投影原证据，不再admit工具/请求模型/地图。正文说明移除数量及“尚未匹配不表示不存在”，不能把候选分母缩小解释为核验能力或用户收益提升。
- `day_suggestions`中全局假设附着末日；除改地点日外，引用被移除名称的展示也从同一proposal重投影，避免后续编辑复用时残留。无引用的其他日展示保持；未修改日的地图/道路/签名/观测不改。历史和命令重放消费最终版本快照，保留已有task_envelopes/Wiki/守卫/候选确认/分段地图/legacy兼容。

## 验证与实际失败

冻结3个修前源文件及SHA、修前2反例均失败：未匹配自动景点仍残留正文/JSON。首轮实现仍2失败，原因是Wiki关闭也返回非空状态对象，误被当作Wiki材料；补设计后仅明确disabled且无内容/来源/error的空状态放行，实际Wiki资料/异常/未知继续阻止修订。失败原件保留。

随后2专项+28原runner合同30通过；扩展42项通过；66新增+119相关185通过；再补全局假设依赖及修订后CAS冲突，新专项68通过。新测试覆盖首尾/中间移除、保留道路与原观测、无新增I/O/配额、全部保护条件、当前按钮定位、正文/候选/地图/历史/重放一致、同Run单次修订、严格合同、预算/取消及版本冲突不提交。

实际命令（前两条属于修前与首轮真实失败记录，当前源码不应重现失败）：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_itinerary_revision_loop20.py -q --tb=short --junitxml=.dev-run/architecture-loop20/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_itinerary_revision_loop20.py -q --tb=short --junitxml=.dev-run/architecture-loop20/initial-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_itinerary_revision_loop20.py tests/test_domain_handler_loop7.py -q --tb=short --junitxml=.dev-run/architecture-loop20/related-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_itinerary_revision_loop20.py tests/test_domain_handler_loop7.py tests/test_structured_itinerary_loop6.py tests/test_itinerary_journey_20261029.py tests/test_itinerary_map_entry_20261029.py -q --tb=short --junitxml=.dev-run/architecture-loop20/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_itinerary_revision_loop20.py -q --tb=short --junitxml=.dev-run/architecture-loop20/final-new-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop20/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop20/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop20/archive_evidence.py
```

累计候选：actual-release叠加**40源文件（22新增，含2离线evaluation模块）/60测试模块1520项=1516通过、4跳过、0失败**，XML suite 397.462秒。loop新增累计690项，不累计重跑。测试数据库、合成账号和受控provider隔离，不复制.env/data-prod；Windows localhost/事件循环内部socketpair用正常限定escalation，不放开真实外部调用。8类39条件foundation合同通过，原11次领域model admission/10次tool admission/65次合成transport；contract_passed=true但release_eligible=false，不代替完整独立质量或真实服务验收。工作区/候选40源码SHA一致、原release40目标SHA不变；前轮6个运行模块SHA保持，无模型/Jev/排序参数或配额调整。

证据：[实际结果](evidence/architecture-loop20/cycle20-result.json)、[累计XML](evidence/architecture-loop20/candidate-tests.xml)、[修前失败](evidence/architecture-loop20/before-tests.xml)、[首轮Wiki误判失败](evidence/architecture-loop20/initial-tests.xml)、[185相关](evidence/architecture-loop20/expanded-tests.xml)、[68最终专项](evidence/architecture-loop20/final-new-tests.xml)、[任务gate](evidence/architecture-loop20/task-gate-report.json)、[任务观测](evidence/architecture-loop20/candidate-observations.json)、[源码SHA](evidence/architecture-loop20/candidate-sources.json)、[差异](evidence/architecture-loop20/candidate.diff)、[原运行模块SHA](evidence/architecture-loop20/unchanged-runtime-check.json)、[隔离](evidence/architecture-loop20/network-isolation.json)、[证据SHA](evidence/architecture-loop20/evidence-sha256.json)。修前3源码及测试/规范/CLI/检查脚本一并归档；未将合成实验包装为真实服务或自然人收益。

## 发布状态、限制与回退

未部署、未迁移生产schema、未重启、未外发生产资料、未追加真实provider，旧4次模型额度不复用。实际release仍`20261013-002655-93aa2b`，greenagent.top/data-prod/8001/命名隧道/网络及既有重启限制保持；其他dirty不打包。

本单元仅确定性删除可证明为自动建议且未匹配的点，不解决交通时间/天气/开放预约/替代点生成/全程可行性，不允许把未匹配解释为不存在。Wiki材料相关规划、其他领域完整revise、约束应用、持久化恢复/保留/跨库/完整PlanArtifact、完整受管门禁、检索/Jev先审及实测依赖均待。旧auth和家庭模型前异常延迟根因仍未定位。foundation通过不等于release_eligible。

回退：仅恢复冻结的domain_execution/handler/journey三个本轮源码改动并移除本轮新增revision模块接线，保留前19轮和其他dirty；本轮没有生产回退动作或数据删除。下一独立单元优先持久化Run中断恢复与保留合同，再补完整门禁与授权范围内限定发布；11项未达到全部验收条件，不关闭心跳。
