# 第二十七轮：公共行程快照与版本比较的鉴权冷读取接口

2026-11-02，Asia/Shanghai。承接[先行设计](../design/agent-public-plan-http-loop27.md)及[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，49新增/194相关、独立窄审及actual-release累计候选通过；未部署，A03/A09和11项未整体完成。** root是唯一主执行；独立复查仅读源/定向合成测试，没有第二全套或架构执行器。

## 实际实现及语义

chat注册两条精确GET：`/api/travel/public-plan`接受conversation_id/run_id，`/api/travel/public-plan-comparison`接受conversation_id/left_run_id/right_run_id。均auth_required=True，handler自身仍先要求current_user.user_id有效字符串，不依赖全局AUTH_ENABLED测试开关，也不使用会初始化agent且异常放行的旧会话helper。没有POST或前缀路由。

新server/public_plan_archive.py只用固定paths.DATA_DIR/dialogue_state.db及RunJournal轻path对象，调用loop25/26已验证的只读接口；没有构造DialogueStateStore、访问handler.agent、main/模型/STM writer、schema、归档或自动恢复。query限定1024字符、恰好定义键、各一非空值、严格UTF-8/parse_qs，cid与run格式沿既有合同；user_id/db_path/附加键、重复/空/坏编码/双编码斜线等400先于storage。身份不来自query/body，不请求用户LLM key。

单读缺库/旧schema/缺final/未知/foreign固定404；比较任一未知/foreign同404，owned缺final保留200/missing_final_snapshot，不说state从未提交。异task不对齐；内容/引用/来源时间/几何/覆盖/state_committed及response_delivery=unknown原样。损坏、丢receipt或超载荷固定读取503，不透传journal原“保存/发布”错误或路径/SQL。HTTP全局no-store、公共polling gateway、鉴权与限流机制不改；没有新UI/自动轮询/外部服务或模型/Jev/检索/排序/预算变化。

只读指任务/Run/快照及观测库。原真实鉴权仍可更新独立accounts库的session last_active，原安全审计保持；没有声称整个HTTP请求全库零写。接口不证明回复交付、新鲜性、完整PlanArtifact或推荐质量。

## 验证与失败留痕

- 修前两条真实registered GET缺失，各失败；实现后初2通过。首48专项全部通过，再补正常core日改经两个HTTP handler读取与Python值完全相同且无新model/tool调用，最终49项纳194相关全通过，34.63秒，无新警告。
- 参数/登录优先、unknown/foreign固定404、owned无final、只读SQL authorizer拒DML/DDL、无agent/schema/writer、legacy/缺库不创建、坏hash固定读取错误与冷子进程均通过。冷子进程禁main/agent.core/生成模型/检索导入，DATA_DIR缺目录保持未创建。
- 真实127.0.0.1 HTTP使用原_dispatch和send_json，隔离AccountManager正常register/login/link与真实session验证（非身份stub）；PUBLIC_GATEWAY=true/polling下验证无token/坏token401、另一账号404、本人200、附加身份参数400、POST404、坏hash503及no-store。task/Run库SQL authorizer拒写，accounts/session/audit隔离保留，未改变认证实现。原root/候选正式测试均可复现，不外发生产或真实模型/地图请求。
- 独立窄审10个唯一检查已有通过证据：首轮9过/1冷进程守卫过宽失败；原守卫误禁既有纯demand模块导入，设计禁止的是状态写入器构造。保留原脚本/XML，允许纯导入且仍封锁DialogueStateStore构造后，只重跑该项1过。不是产品缺陷或完整10项同次重跑；不累加成11项。独立_dispatch检查身份管理器为stub，不冒充真实账号/socket E2E，后者由正式测试提供。
- 独立10个产品来源SHA前后不变且与限定candidate逐项一致；期间设计补充session/audit限定，文档SHA变化另录，不伪称文档也不变。旧chat整个模块AST扣除新增两个handler/两个route后与冻结输入一致，其余44前轮源SHA保持；原快照/比较/历史/命令恢复合同未修改。

最终actual-release候选**46源文件（28新增，含2离线evaluation模块）/67测试模块1826项=1822通过、4跳过、0失败**，控制台247.23秒、76条既有utcnow警告保留。49新增专项从同一次最终累计XML精确提取，loop新增累计996，不累计重跑/独立测试。8类39foundation通过，11model/10tool admission、65受控transport，contract_passed=true但release_eligible=false。不以测试通过数推导推荐质量或自然人收益，不从耗时差异推导性能提升。

## 实际命令与证据

```powershell
.venv/Scripts/python.exe -m pytest tests/test_public_plan_http_loop27.py -q --junitxml=.dev-run/architecture-loop27/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_http_loop27.py -q --junitxml=.dev-run/architecture-loop27/initial-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_http_loop27.py -q --junitxml=.dev-run/architecture-loop27/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_http_loop27.py tests/test_public_plan_comparison_loop26.py tests/test_public_plan_snapshot_loop25.py tests/test_history_readonly_loop10.py tests/test_command_recovery_loop9.py -q --junitxml=.dev-run/architecture-loop27/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop27/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop27/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop27/run_candidate.py *> .dev-run/architecture-loop27/candidate-console.txt
.venv/Scripts/python.exe .dev-run/architecture-loop27/archive_evidence.py
```

专项/相关和累计通过正常自动审批的require_escalated运行，授权作用为合成账号/DB、受控localhost/asyncio与测试子进程；没有拒绝或规避，0新真实provider，旧4次不复用。最终归档核对46工作区/候选及原release目标SHA、冻结chat/其余44源、67测试模块/规范/旧codec fixture与独立10来源前后/候选和证据hash。

最终归档核对的首次检查已通过全部文件hash，随后把Windows清单键的反斜线误按POSIX斜线查找而断言停止；文件及嵌套独立清单均存在。只把核对条件改为Path规范化重查，没有改产品、清单内容或重跑测试。

证据：[结果](evidence/architecture-loop27/cycle27-result.json)、[限定来源与原release SHA](evidence/architecture-loop27/candidate-sources.json)、[最终累计XML](evidence/architecture-loop27/candidate-tests.xml)、[49专项提取](evidence/architecture-loop27/final-new-tests.xml)、[修前缺路由失败](evidence/architecture-loop27/before-tests.xml)、[194相关](evidence/architecture-loop27/related-tests.xml)、[旧chat AST/保持来源](evidence/architecture-loop27/compatibility-check.json)、[foundation](evidence/architecture-loop27/task-gate-report.json)、[独立窄审报告](evidence/architecture-loop27/http-review/reader-review.md)、[独立来源绑定](evidence/architecture-loop27/independent-candidate-binding.json)、[总SHA清单](evidence/architecture-loop27/evidence-sha256.json)。

## 部署、回退与未完成项

未部署/生产迁移/重启，不整包上线其他dirty。greenagent.top/data-prod/8001/命名隧道/网络与受管限制保持。回退仅撤新增只读适配器/两个路由接线，冻结chat来源已保存，Run/快照/观测/用户数据不删除。

完整产物/profile/wiki/Decision/各视图统一、交付与显式有界继续/有效期/保留删除/跨库、其他领域/完整门禁/限定发布、既有auth和家庭异常延迟、独立质量与自然人实测仍待。KB K1–K4已批准范围可准备，未批标签/模型/阈值/真实服务/发布仍具体表格先审。11项未完成，心跳ACTIVE。
