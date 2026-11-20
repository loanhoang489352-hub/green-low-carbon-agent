# Loop第八轮：持久化命令门禁与已完成响应重放

心跳2026-10-31T17:42:08.270Z，实施日期2026-11-01。先写[命令/产物合同](../design/agent-command-receipts-loop8.md)，后实施与相关验证。**增强入口可选command_id的数据库claim、STM产物分阶段提交与完成重放已接线验证，未部署；A03/A09整体仍未完成。**

## 实际实现与保证范围

- 新`agent.commands`在增强入口最外层进行门禁，早于账号进程锁、Run、会话创建和业务写入。32位小写hex编号按账号隔离；同编号同内容仅一个SQLite claim，内容不同拒绝。无编号保持原入口行为，不自动改写旧POI按钮身份或自动重试用户请求。
- 同一dialogue_state.db附加agent_commands，保存指纹、token/epoch、状态、run/cid及产物hash等最小元数据，不存原消息/定位/响应blob。journal绑定时关联当前命令；条件更新保护结束回执，不依赖同进程锁。执行中/失败/取消/冲突/缺失产物均不盲目重做。
- 公开响应产物附加到原STM assistant metadata，复用原用户归属、50条和180天保留边界。统一保存写command_marker；Run收尾前将公开字段、hash和同scope标记附加一次，检查原正文/会话一致。使用DB最新payload的短事务，保留其他实例后来追加的消息；不追加第二轮。对话删除或消息淘汰同时去掉响应blob，ledger只留最小回执。
- 顺序为claim→原业务→staged STM产物→Run终态→命令回执。公开字段限制规范JSON/无NaN/2MiB，不缓存内部RAGcontext等；metadata经过原历史投影不会送入模型正文。重放验证账号、cid、run、两层标记、payload hash与终态journal，从journal重建原Run摘要；只添加replayed回执，不产生新模型/领域工具、任务更新、画像、计划、报告或消息。
- 完成/partial都可重放。若仅完成回执写失败，而原Run已done/partial且STM产物完整，重复请求可补回执；不判定其他epoch已经死亡、不重放未结束工作。四个不完整边界（Run起始、STM保存、产物附加、Run终态）均拒绝命令完成及重复执行。停止前不占用编号，执行中取消保留cancelled回执；不会声称回滚此前已保存的事实/任务。
- JSON增强、stream-trace和jobs接收编号；从原body而非丰富后的定位计算内部指纹，忽略客户端自报hash。其他旧端点携带编号明确400拒绝。冲突/依赖失败分别保留409/503或SSE固定error，job审计同状态；重放流式发送已保存正文，保留原trace，不伪造当前实时工作。

这不是跨库原子事务：state/profile/household/STM/report仍有独立提交；中断的业务操作不会自动续跑。HTTP定位丰富仍可能先于agent门禁，测试明确两次请求会两次丰富定位；只保证增强领域工作不重复，不能宣称所有外部调用/重试已统一预算。前端本轮未接命令编号复用与重启后job重连，不改变现有POST不自动重试政策。账号注销沿用软禁用/会话失效，未新增全资料硬删除承诺；ledger/journal保留治理仍待后续。

## 验证

新增`tests/test_command_receipts_loop8.py`展开46项，包含独立Python进程竞claim、同时生成中的重复请求、不同账号/输入、正常/partial重开重放、start_new不重复开会话、取消/冲突、四个收尾故障、仅终态+产物可补回执、坏payload/hash/两层marker/删除/淘汰/超限拒绝、不可变及跨账号读取、陈旧STM实例附加不覆盖较新消息、家庭review/计划/画像/报告只发生一次、相同POI确认命令不再次应用、元数据不进模型历史、JSON/SSE/jobs原body指纹/错误码及不支持入口拒绝。

初始无编号兼容92通过（27.23秒）；新增首组43通过（36.00秒），补家庭/确认/提示隔离后46通过（42.41秒）。没有失败；上述重跑不与最终组合累加。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_command_receipts_loop8.py -q --junitxml=.dev-run/architecture-loop8/commands-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop8/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop8/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop8/archive_evidence.py
```

actual-release独立候选累计overlay **24个应用文件、10个新增模块**（前轮22，加commands与既有memory/short_term）。short_term对实际release的diff仅本轮两个附加/读取方法；其他dirty工作未带入。其余源码/web/config/plugins/knowledge_base及因子来自实际release，不复制生产data。相关39模块**965项=961通过、4跳过，0失败，178.95秒**；4跳过仍为旧1高德/3Jev真实可选项，52条既有utcnow弃用告警保留。扩大覆盖的既有STM/取消/流模块15项不算新测例；Loop新增专项累计214项，不能据此推导自然人收益或真实推荐成功率。

独立进程、临时SQLite和localhost按正常权限验收；所有模型/地图均为合成受控响应，**真实provider请求0**，旧4次额度未复用，没有生产资料外发。新增schema仅隔离库创建。24项工作区/候选SHA一致，实际release路径及目标SHA仍等于构建前值。

证据：[结果](evidence/architecture-loop8/cycle8-result.json)、[最终XML](evidence/architecture-loop8/candidate-tests.xml)、[新增46项](evidence/architecture-loop8/commands-tests.xml)、[原无编号兼容](evidence/architecture-loop8/compatibility-initial.xml)、[源SHA](evidence/architecture-loop8/candidate-sources.json)、[diff](evidence/architecture-loop8/candidate.diff)、[模块集](evidence/architecture-loop8/test-modules.json)、[证据SHA](evidence/architecture-loop8/evidence-sha256.json)。

## 部署、回退与下一步

**未部署、未重启、未迁移生产库、未改域名/隧道/网络/配置。** 当前线上仍是前批已发布修复；本轮24文件是累计架构候选。

回退增强命令装饰器、STM marker/附加、Run hook及HTTP接线，保留已存命令最小表、STM metadata和用户新消息以核对，不删除/重放未完成命令；既有Run/CAS/领域阶段保持。当前无需线上回退。

下一步接客户端命令身份/恢复及剩余领域生命周期、补任务门禁，然后准备包含限定SHA、备份、回退和受管操作的阶段发布。真实生成模型遵循新JSON的验收需要另明合成载荷和预算，不复用旧额度。A03未完成业务恢复/全provider预算/保留治理；A09尚无完整PlanArtifact/Observation/Decision/profile/evidence版本关系，不能把本轮命令响应快照冒称全部方案版本架构完成。检索/Jev20题先审与自然人实测边界保留；loop继续ACTIVE，无当前必须用户操作项。
