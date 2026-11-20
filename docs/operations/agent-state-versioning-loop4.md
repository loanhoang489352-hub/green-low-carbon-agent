# Loop第四轮：任务状态CAS及旧结果冲突合同

触发时间：2026-10-31T15:29:06.141Z（北京时间10月31日23:29）。本轮按当前实际文件接续第三轮，不按心跳时间倒退或覆盖已有11-01文件；各轮结果以源码/候选SHA为准。先读项目记忆、loop、审查和台账，写[本单元设计](../design/agent-state-versioning-loop4.md)后实现。**增强任务状态的CAS已接线，独立候选验证通过，未发布；A03仍未整体完成。**

## 实际实现

- DialogueStateStore新增revision列，旧表首次连接采用事务加锁/二次核对后幂等补列，保留旧JSON及updated_at。新增列与迁移只在隔离测试/候选库执行，没有打开或迁移生产dialogue_state.db。
- 新StateSnapshot兼容dict，revision/存在标志/数据库与账户会话scope只在Python属性中，JSON及模型输入仍只有原任务数据。deepcopy保留独立版本，task.version不与数据库revision混用。
- 新load_for_update用于实际core增强入口首次任务读取；save(snapshot)以revision条件UPDATE，未存在快照用INSERT ON CONFLICT DO NOTHING。成功commit后更新此快照版本，竞争输家固定StateConflict，不重试工具/业务、不覆盖赢家。
- 旧load返回普通dict；旧plain-dict save保留兼容性但原子revision+1，使受保护快照失效。该兼容路径仍可无条件覆盖其他legacy写，不能称全部接口已强制CAS。
- Snapshot即使为空也不能跨账号/会话/数据库转存，沿用原RunContext取消检查与任务owner验证。
- 普通同步聊天映射409 CONFLICT；jobs终态failed/固定公共错误/审计409；两种SSE已开始200时发CONFLICT error事件，不发done。原403账号归属分支保留。

## 验证、失败与结果

新增`tests/test_state_versioning_loop4.py`展开16项：旧schema保原始payload/时间和重复迁移；多连接并发迁移；版本递增但元数据不进JSON；缺失快照双建只一方成功；deepcopy/advance_state独立revision；legacy写使旧snapshot失效；空快照跨账号/会话/DB拒绝；五线程独立连接一个CAS赢家；真实另一个Python进程更新后父快照被拒；实际增强旅行在受控候选模型阶段由另一store更新，迟到路线结果不能写回任务、STM没有旧回复；job固定冲突/409审计、同步409、trace和旧SSE错误终态。

首次测试40通过/1 fixture错误：导入itinerary_chat后漏导其依赖chat fixture；补齐。随后42通过/1失败为测试写错既有路由名称（trace-stream vs实际stream-trace），改为真实路径。两份原失败XML留存，没有将其算应用缺陷或静默跳过。最终工作区新增16+既有任务13+RunContext15共44通过，5.11秒。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_state_versioning_loop4.py tests/test_task_context_20261022.py tests/test_run_context_20261101.py -q --junitxml=.dev-run/architecture-loop4/initial-tests.xml
python .dev-run/architecture-loop4/build_candidate.py
```

actual-release独立候选overlay累计13白名单应用文件（前轮10，加state_version、chat路由、chat_jobs，5新增应用文件），其他src/web/config/plugins/知识与因子仍从实际release复制；没有复制生产data。相关组合为前轮30模块加本轮state_versioning与既有task_context，共32模块：**760项=756通过/4跳过，0失败，28.94秒**。在candidate目录用项目venv的pytest输出`../candidate-tests.xml`；新16测试与旧回归/各次重跑不累加为独立效果样本。4跳过仍为1高德/3Jev真实可选测试，不算通过。

本地候选验收按正常权限仅用临时合成SQLite、受控模型/路线和localhost。子进程只对传入临时state.db读写，无生产账号/对话/画像或真实provider请求。证据：[新专项结果](evidence/architecture-loop4/initial-tests.xml)、[联合候选](evidence/architecture-loop4/candidate-tests.xml)、[结构性结果](evidence/architecture-loop4/cycle4-result.json)。

## 保护范围、发布与下一步

CAS只保护dialogue_state，本轮增强入口冲突后不保存旧STM回复或发成功结果。此前已提交的确认画像/独立家庭draft计划及报告不受本CAS回滚；它们可能早于最终任务CAS写出，尚需持久化Run/Artifact提交回执协调。不能因此宣称已解决跨库原子性、命令幂等、作业重启恢复或所有legacy写并发。

所有actual-release白名单SHA仍为本轮构建前值；**没有发布、重启、生产schema/配置/网络变更**。保留原固定域名/隧道与重启额度，后续形成阶段候选再限定发布。未来部署须按设计说明迁移revision；回退旧代码保留该列和新消息，整批停用CAS接线，不能混跑旧不增revision写入者并声称新CAS仍完整保护。

下一工作单元为持久化Run/step与版本提交回执，然后A02结构化日程和A01领域handler抽取。A03此阶段已有共享取消/预算和增强任务状态CAS；Run持久化、命令幂等、跨产物提交仍未实现。20题先审及旧4次真实模型额度耗尽约束保留。心跳继续，没有必须用户当前决定的事项。

源码/差异：[候选SHA](evidence/architecture-loop4/candidate-sources.json)、[diff](evidence/architecture-loop4/candidate.diff)、[证据SHA](evidence/architecture-loop4/evidence-sha256.json)。
