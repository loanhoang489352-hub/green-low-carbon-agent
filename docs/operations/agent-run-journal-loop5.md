# Loop第五轮：增强运行/步骤持久化及state同库提交回执

本轮触发：2026-10-31T15:55:06.573Z（北京时间23:55），环境日期已进入2026-11-01。按实际文件和前轮进度继续，不改写旧证据时间。先写[设计](../design/agent-run-journal-loop5.md)，后实现及相关验收。**运行/步骤元数据和state同事务回执已接实际增强入口，候选通过，未部署；A03/A09整体未完成。**

## 实际实现与保护范围

- 新RunJournal在同一dialogue_state.db中附加agent_runs、agent_run_steps、agent_state_commits表。只存账号/会话/运行/worker epoch、固定状态码、数字预算、步骤类别/状态/耗时和revision回执；不复制用户消息、画像摘录、定位、Trace label/detail、模型/工具原始结果或异常。
- 增强入口确定cid后start，核心嵌套ReAct共用；单独直接ReAct尚无统一持久化绑定，摘要仍标request_local。运行摘要对增强路径标sqlite_journal，故障标journal_unavailable，不伪称记录完整。
- Trace最小投影通过run_id:index关联并幂等更新，绑定前memory步骤补入；未知类别/status归other/unknown，非法/无限耗时不入库，步骤上限1024。记录时间是journal接收观测时间，不是提供商网络起止或原始模型思维。
- state更新与revision回执使用同一SQLite transaction，run必须同owner/cid/path、同epoch且仍running；state写或receipt失败共同回滚。记录guarded模式，legacy plain写仍不是强CAS。此原子性只涵盖任务state与其回执，不包括STM、家庭plan、HTML文件和画像的跨库原子事务。
- RunContext持久化done/partial/failed/cancelled/conflicted终态，终态更新和step写入用单条SQL running谓词拒绝迟到覆盖。家庭增加plan_commit.status；应保存但失败、对话/profile提交失败、明确模型失败或旅行coverage.partial时记partial。合法预览不算失败。这里是本轮交付完整性，不等于跨轮Task已经完成或用户节能收益。
- 步骤落库错误标不完整，下一checkpoint停止新工作/提交；正常终态落库失败不能发布done。异常收尾无法写库时不掩盖原异常，保留running记录供后续核对。list_unfinished按账号/会话过滤、限量并标requires_owner_verification；别的epoch尚running不自动认定死亡，不自动重放/改状态。

## 验证

新增`test_run_journal_loop5.py`展开18项：重开store读取run/steps/state receipts、敏感字段与预算白名单、非法step index、重复run/跨账户和会话拒绝、不同epoch未完成记录只列举、故障注入后state/receipt共同回滚、终态后拒绝旧state、终态竞写单赢家、finalization故障不发布成功、真实增强旅行正常/取消/冲突/对话保存失败、步骤落库失败不查provider、家庭应保存失败记partial。

工作区先运行原RunContext/CAS/日程/Trace组合59通过，再运行新增journal+RunContext+CAS组合49通过（7.63秒）；均为隔离临时库与受控provider，没有真实服务请求。结果不与最终组合累加。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_run_journal_loop5.py tests/test_run_context_20261101.py tests/test_state_versioning_loop4.py -q --junitxml=.dev-run/architecture-loop5/journal-tests.xml
python .dev-run/architecture-loop5/build_candidate.py
```

actual-release独立候选累计overlay15白名单应用文件（前轮13，加run_journal与trace，6新增模块），其他源码/网页/config/插件/知识及因子从实际release复制，没有生产data。相关33模块**778项=774通过/4跳过，0失败，43.40秒**；4跳过仍是旧1高德/3Jev真实可选测试，不算通过。新增18项、loop累计79项新专项，不能把各次重跑或旧627算作额外独立效果实验。

最终命令在candidate目录使用项目venv，测试集为前轮32模块加test_run_journal_loop5，XML输出`../candidate-tests.xml`。实际localhost和临时子进程CAS测试按正常权限运行；不发真实模型/地图请求。Schema只在候选/临时库创建，未触碰生产库。

证据：[新增组合](evidence/architecture-loop5/journal-tests.xml)、[最终候选](evidence/architecture-loop5/candidate-tests.xml)、[结构性结果](evidence/architecture-loop5/cycle5-result.json)、[候选SHA](evidence/architecture-loop5/candidate-sources.json)、[diff](evidence/architecture-loop5/candidate.diff)、[证据SHA](evidence/architecture-loop5/evidence-sha256.json)。目标源和候选SHA一致，实际release白名单仍等于构建前SHA。

## 发布、回退与下一步

**未发布、未重启、未迁移生产schema、未改网络/域名/配置。** 保留当前监督器额度，后续形成包含产物提交和恢复边界的阶段候选再限定发布。回退撤销绑定/步骤观察/同库回执调用，保留新增表、revision和用户新消息；本轮无线上变更，不执行线上回退。

仍待实现：命令幂等/完成结果重放、owner死亡验证及业务有界恢复、跨库Artifact提交、记录保留/账户删除联动，以及全部HTTP/图分支迁入统一持久化runner。A09尚无完整的Observation/Decision/Artifact版本关系。不得把“能重开库看到运行”写成“重启已能自动继续外部操作”，也不能把同库state receipt写成跨库事务。

下一轮推进版本产物/命令回执和有界恢复，并接A02结构化日程、A01领域handler抽取；20题先审/旧4次真实模型额度耗尽/自然人实测边界保持。心跳继续，当前没有必须用户操作事项。
