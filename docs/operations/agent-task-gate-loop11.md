# Loop第十一轮：任务合同门禁与换城天数衔接

2026-11-01，接20:59心跳。按[先行设计及发现补录](../design/agent-task-gate-loop11.md)完成本单元。**候选绑定的离线foundation合同gate已实现验证；发现并修复城市更正带天数时丢任务身份，未部署。第十一轮不表示11项架构改造已经完成。**

## 实际实现

- 新evaluation.agent_stage及scripts/eval_agent_stage.py，纯本地观测验证，不导入agent/模型、不发服务请求。源码/web、提示词相关模块、配置、知识库、因子、规范与任务/地图夹具/CLI均绑定SHA；不读取.env/data/logs。候选内容变化后旧观测拒绝，不能沿用旧成功报告。
- 固定8类合成任务、39个硬条件：旅行整城更正；命令重放；家庭舒适与正常落库/计划卡报告同序；迟到取消；独立进程恢复；未知线路partial；JSON/SSE/jobs产物合同；旧按钮与重复确认。观测只存类别、布尔条件、结果枚举和受限计数/耗时，不保存原请求/正文/画像/坐标/密钥/报告能力链接。
- 执行通过Schema Registry和实际AccountManager/UserProfileManager/STM/GreenAgent正常构造器初始化隔离数据库，没有手写简化家庭表。可选RAG关闭、远端记忆embedding关闭、Wiki关闭、规则路由/Jev关闭；实际ResponseGenerator/prompt/地点路线解析/硬守卫/计算/状态/命令/保存照常运行，仅provider transport受控。SQLite连接守卫限制到临时目录，未控制网络访问即使测试失败。
- gate对缺用例、条件不通过、非正常schema或错误结果拒绝合同；对重复/未知ID、缺条件/非布尔、负数/NaN/伪计数、未知敏感字段、绑定错误拒绝输入。CLI合同通过0、合同失败1、输入无效2；无效输入覆盖输出为失败报告，避免旧成功残留。报告明确contract_passed与release_eligible分离。
- 本次正常任务暴露“改去苏州”能更新，但“改去苏州一日游”被当新任务：travel.state新增精确城市更正识别，可带有界天数，保留task_id、递增版本，天数/城市入当前任务并清旧点、结构候选和几何；不带天数保留原时长/起点。另开/新行程仍新任务，假设/引用/第三方/不确定/否定/单日/未知景点不能升级为整城更正。新helper空目标先拒绝，不让explicit_new对None做正则。

这里的complete是合成公共景点/相邻段与家庭行动合同完成，不是门到门可行性、开放预约核验或实测收益。报告的contract_fraction=1仅表示本规范8项满足，不能叫推荐有效率。6.73秒是受控软件路径耗时，不能推算真实provider规划时长/成本。

## 验证与失败留痕

本轮新增58项：实际任务/最终gate9项、门禁输入与CLI28项、城市修订边界21项；loop新专项累计327项。主要过程如下，重跑不相加：

- 首轮正常任务9项：4通过、5失败，42.10秒。真实城市+天数任务身份断裂；三项被测试守卫误拒（Windows SQLite URI路径%7B/%7D未解码），聚合缺项失败。修城市衔接和测试路径解析，不扩大连接权限。
- 第二轮任务/gate/既有城市回归51项：49通过、2失败，16.02秒。恢复误把完整API tool_result与有意受限的历史presentation比较；改为分别比较原公开投影与原命令响应，不要求历史暴露内部字段。独立进程禁止core/main初始化本来已通过。
- 工作区专项54通过，14.63秒；打包脚本漏建新evaluation目录，之后错误地启动了未完成候选的收集，产生2项ModuleNotFound错误。修打包父目录创建；保留收集失败XML，不作为业务执行结果。
- 首个完整候选1094项=1090通过4跳过，115.05秒；追加不完整更正目标反例后，新增helper两个None正则错误先复现（19通过2失败），再加空值拒绝。它是本单元未上线候选问题，不能描述成既有生产事故。
- **最终actual-release候选46模块1098项=1094通过、4跳过、0失败，120.16秒**。53条既有utcnow告警（本轮正常家庭任务多1条），4跳过仍旧1高德/3Jev真实可选项。正常获准本地HTTP/独立进程验收，未扩外部provider权限。
- **最终任务gate：8/8任务、39个硬条件满足，contract_passed=true、release_eligible=false。** 记录11次领域模型admission、10次领域工具admission和65次受控provider transport请求；这些不是全部SDK调用/重试或真实账单。真实provider请求0。旧工作区观测对最终候选实际CLI核对返回INVALID_STAGE_EVIDENCE，失败报告已保存。

主要命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_agent_stage_tasks_loop11.py tests/test_agent_stage_gate_loop11.py tests/test_agent_stage_state_loop11.py -q --junitxml=.dev-run/architecture-loop11/task-gate-qualified.xml
.venv/Scripts/python.exe .dev-run/architecture-loop11/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop11/run_candidate.py
# run_candidate成功后调用以下CLI，观测由真实任务用例产生
.venv/Scripts/python.exe scripts/eval_agent_stage.py --root .dev-run/architecture-loop11/candidate --specification .dev-run/architecture-loop11/candidate/tests/eval/agent_stage_cases_v1.json --observations .dev-run/architecture-loop11/candidate-observations.json --report .dev-run/architecture-loop11/task-gate-report.json
.venv/Scripts/python.exe .dev-run/architecture-loop11/archive_evidence.py
```

累计白名单**30个src/web源文件（含2个仅验收用evaluation模块）、14个新增源文件**；另有CLI/合成规范和测试源码单独SHA，均不接生产HTTP。其余源码、web、config、plugins、KB来自实际release；未混入其他dirty内容、未复制生产data。候选与工作区目标SHA一致，实际release路径及目标SHA保持。

证据：[结果](evidence/architecture-loop11/cycle11-result.json)、[最终XML](evidence/architecture-loop11/candidate-tests.xml)、[规范](evidence/architecture-loop11/agent_stage_cases_v1.json)、[实际观测](evidence/architecture-loop11/candidate-observations.json)、[gate报告/绑定](evidence/architecture-loop11/task-gate-report.json)、[旧观测拒绝](evidence/architecture-loop11/old-observations-rejected.json)、[源SHA](evidence/architecture-loop11/candidate-sources.json)、[diff](evidence/architecture-loop11/candidate.diff)、[模块集](evidence/architecture-loop11/test-modules.json)、[首次失败](evidence/architecture-loop11/tasks-initial.xml)、[第二轮失败](evidence/architecture-loop11/task-gate-recheck.xml)、[打包收集错误](evidence/architecture-loop11/candidate-collection-before-directory-fix.xml)、[补充空目标反例](evidence/architecture-loop11/incomplete-target-before-guard.xml)、[证据SHA](evidence/architecture-loop11/evidence-sha256.json)。

## 未部署与下一步

**未部署、未重启、未迁移生产库、未改域名/隧道/端口/数据目录/网络配置。** 当前线上仍前批已发布修复；不复用旧4次额度，不外发生产资料。

这是开发者合成合同gate，尚未接入受管发布步骤，也不等于独立质量门禁。当前绑定含验收模块；发布阶段须分别固定runtime清单与verifier清单再核对，不将候选绑定冒称线上release指纹。真实JSON provider遵循需新载荷/预算；独立任务审阅、画像/Wiki/Jev对照、真实RAG启用启动、可选Graph/ReAct尚未由本轮验收覆盖；旧auth浏览器偶发超时仍未定位。不能把未运行/跳过填成通过。

A01家庭/导航共同阶段、A03全provider预算/未完成业务恢复/跨库协调/保留治理、A02完整修订循环及其他领域优化继续。下一单元优先剩余共同领域生命周期与预算，再完整发布门禁和限定阶段发布；Jev/检索20题先审与自然人实测依赖保持。回退只停用离线gate/规范，并还原本轮state更正补丁，保留原Run、命令、消息和用户状态，不逆迁移数据。心跳ACTIVE，无当前必须用户操作项。
