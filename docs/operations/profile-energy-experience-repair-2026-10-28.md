# 画像回写与家庭节能补问体验专项实施记录

日期：2026-10-28。状态：本专项已实现、隔离回归通过；core 同会话更正集成、整体发布由主任务负责。本专项未改生产数据库、真实账户、定位、会话、环境、密钥或服务。

依据：[专项先行设计](../design/profile-energy-experience-repair-2026-10-28.md)。已读长期记忆和10月22/23日记录。主任务提供的问题类别用于选择测试，所有新例句、金额、账号与任务均为合成替代，未保存真实私密原文。

## 核实的问题与实际改动

现代码已经有同步 SQLite 画像事务、图投影、提交回执和家庭方案先行，不能把全部失败归为 Wiki 异步，也不能把10月21日旧问卷阻断当作当前仍然必然发生。新测试确认两项当前缺口：中文口语金额/每吨前置单位未解析；补问同轮给两个冲突数值时，循环用最后一句覆盖前一句。

- 新增 `src/user_profile/quantities.py`：完整表达式解析 CNY，支持中文整数/点小数、元角分、口语元后单数字及每吨/每立方米/每方前后单位；不通过全局中文数字替换来猜字段。拒绝不完整数值、范围、负数、错币种、错单位、超界与残余无关文本。水价0 < value <= 100元/m³，账单0 <= value <= 5000元/月；期间仍由原明确自述/当前槽位确定。
- `src/user_profile/domain_mining.py`：主动明确自述复用同一解析器；按字段保存 estimated/per_m3/month 元数据，仍保留第三方、历史、否定、假设和问句保护。没有将裸回复当自由自述保存。
- `src/agent/energy/intake.py`：明确每吨单价与月水费分开处理；同轮标量收集候选后检验一致性，冲突字段不采用，其余明确字段可保留；设备ID和中文标签先规范为相同语义，避免被误判为冲突。
- 新增纯函数 `contextual_energy_correction(message, state, *, user_id, conversation_id)`：仅绑定同账户/会话、当前域energy且active任务有task_id/goal时接受带明确单价单位的更正；只返回water_price_per_m3 typed patch，不写数据或改状态。取消/暂停/完成、新会话、无绑定、裸数、第三方/历史/假设/否定/提问/冲突均拒绝。core调用须通过真实remember_confirmed事务，并传source_text=原消息，不能伪造第一人称前缀；主任务负责集成回执与重新生成方案。
- `tests/test_profile_energy_experience_20261028.py`：83项新行为用例，含真实 SQLite、图/summary一致性、新manager读取、unknown后恢复answered、两账号并发不同字段提交及上下文所有者隔离。无外部模型调用。
- `tests/test_tool_runtime_logic_20261023.py`：经主任务同意，仅修正真实EnergyPlannerTool计划状态断言。真实planner和工具既有合约是normal计划active，旧FakePlanner默认draft断言不适用于该组；新增output与DB状态一致断言。owner、blocked、2/3级完全不写库及其他权限断言保持。未改产品激活行为。

`personalization.py`已备份但无需行为修改。core.py、出行路由和前端不由本专项编辑。

## 先测后改及验证

运行环境：项目venv Python 3.14.3、pytest9.1.1；DATA_DIR、TMP、TEMP、pytest basetemp均在`.dev-run/experience-20261028/profile-energy/`内，LLM_MOCK=true。所有账户均合成，生产数据只读由主任务审查。

第一批45项测试在修复前 **17失败、28通过**，具体失败为中文金额、每吨前置单位、冲突覆盖、由此造成的同步写回缺值；[首次JUnit](evidence/experience-20261028/profile-energy/before.xml)。实现后原组及10月22日事实/core组共94通过。后续新增边界、设备别名和纯函数所有者测试，先分别看到设备别名失败、helper尚不存在失败，再修复。不得将这些重跑次数相加为独立样本数。

最终命令（此前已设置上述隔离环境）：

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/test_profile_energy_experience_20261028.py tests/test_profile_context_facts_20261022.py tests/test_profile_context_core_20261022.py tests/test_energy_intake.py tests/test_energy_intake_persistence.py tests/test_energy_personalization.py tests/test_profile_domains.py tests/test_profile_atomic_writes.py tests/test_structured_profile_graph.py tests/test_tool_runtime_logic_20261023.py tests/test_multiturn_context_contract.py tests/test_multiturn_task_repair.py -q --disable-warnings --maxfail=5 --basetemp='D:\green-agent\.dev-run\experience-20261028\profile-energy\pytest-final-2' --junitxml='D:\green-agent\.dev-run\experience-20261028\profile-energy\final-2.xml'
```

结果：**314 passed，退出码0，16.90s，11个既有warning**。[最终JUnit](evidence/experience-20261028/profile-energy/final.xml)。该组包含83项新增专项和既有事实、核心多轮、补问、并发事务、图投影与真实工具权限测试，不代表314次真实线上用户实验，也不代表并发压测吞吐。

## 备份、回退、限制和下一步

修改前工作树副本位于`.dev-run/experience-20261028/baseline/profile-energy/`，已有文件SHA256分别在manifest.json和tool-test-manifest.json。未使用git reset，不覆盖原有大量未提交工作。回退仅恢复本专项明确的两个现有运行文件domain_mining.py/intake.py与该测试文件，移除本次新增quantities.py及新专项测试可选；不删除或回滚用户数据。personalization.py基线仅供对照，不需恢复。

金额语法有意保持有限：不自动解析中文区间或「几百多」「一百二」等可能歧义的表达，不做年费/双月费折算。家庭缺账单可先给定性行动的既有合同已回归；未擅自扩大到没有设备/人数/证据时保证量化结果。HTTP节能路由现有0级active/1级draft，而工具0/1均active的差异仍存在，本轮未统一该产品行为。

剩余工作由主任务完成：core接入无活跃问卷的同会话更正、真实提交回执和失败分支、多模块联合回归、是否发布及服务验证、PROJECT_MEMORY与总操作索引。此记录不声称已上线或真实模型多轮准确率已完全解决。

## 独立集成审查及后置派生失败补充

按主任务追加请求，只读审查core更正接入并用工作区临时合成探针发现：显式事务成功后context重复写失败会丢失前一步成功字段/partial；context提交后memory_snapshot构造失败会误报事实未保存。探针位于`.dev-run/experience-20261028/profile-energy/test_core_receipt_probe.py`，没有直接编辑core或主任务测试；主任务负责上述集成修复。初次探针因未添加src导入路径收集失败，修正后实际复现，不能将收集错误算行为验证。

主任务要求本专项同时修复`conversation_facts.py`内同类后置窗口：真实主事务完成后读取revision、构造memory_snapshot可能失败。已先补设计、另存baseline和`postcommit-manifest.json`，新增3项行为测试先跑**2失败/1通过**；两个失败均发生在主SQLite已提交之后，[修复前证据](evidence/experience-20261028/profile-energy/postcommit-before.xml)。

实际修复：`apply_explicit_profile_updates`在主事务成功后立即固定saved/status/updated_fields；revision读取失败返回`projection_errors=['revision_read_unavailable']`，snapshot失败返回`projection_errors=['memory_snapshot_unavailable']`，仅日志记录异常类型，不保存异常私密原文。成功字段和真实事务结果不因可选派生失败被改写；主事务False/抛异常仍原样失败，不返回虚假saved。新增模块返回的projection_errors仅为派生状态，不代表主事实保存失败。

补充最终命令：同样隔离DATA_DIR/TMP/TEMP/LLM_MOCK环境，执行`pytest tests/test_profile_energy_experience_20261028.py tests/test_profile_context_facts_20261022.py tests/test_profile_atomic_writes.py tests/test_profile_evidence_logic_20261023.py -q --disable-warnings --basetemp=...\pytest-postcommit-final --junitxml=...\postcommit-final.xml`。结果**157 passed，退出码0，22.82s**，其中新专项已扩为86项。[补充最终证据](evidence/experience-20261028/profile-energy/postcommit-final.xml)。该组与前述314项大量重叠，不能相加为独立样本数。

当前运行文件清单追加`src/user_profile/conversation_facts.py`，回退时按该文件的后置专项基线恢复；保留生产用户事实。本专项仍未改core、发布或更新PROJECT_MEMORY；主任务整体记录决定上线状态。
