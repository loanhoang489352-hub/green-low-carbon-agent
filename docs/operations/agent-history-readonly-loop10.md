# Loop第十轮：历史归档直接读取与公开投影

2026-11-01，接续同目标心跳；loop9完成归档后先补[本轮设计](../design/agent-history-readonly-loop10.md)再改行为，没有重叠执行器。**本人历史GET/POST/列表已脱离agent初始化与STM缓存，公开字段受限；已实现验证，未部署。**

## 实际实现

- 新增server.conversation_archive，直接通过mode=ro/query_only短事务读取归档。会话与conversation_meta同SELECT JOIN并按登录账号过滤，不使用URL/body/query自报user_id。GET和POST共用同一读函数；列表亦不构建STM单例/写schema/全量加载用户消息。不访问handler.agent、个人模型key、画像、定位或模型/地图工具。
- 原历史路由依内存store查归属，缺失/异常后放行，再从agent取历史；现在未知/他人/无归属统一404，无登录401，非法ID400。缺DB不创建目录或文件；已存在却不可用/JSON损坏/单归档超16MiB固定503，不把故障包装成空历史或截短路线。列表仍可显示该归档的元数据，坏/超限preview为空。实际release中的profile.py差异仅history方法，其他dirty画像改动未带入。
- 返回user/assistant正文与时间；metadata只保留intent与重新投影的既有v1 presentation。system/tool内部消息、command_marker/result、claim token/epoch、context/profile、任意诊断不出历史接口。旅行分段几何、家庭卡、凭据URL过滤与明确省略标记保留；旧文字不回填卡，未知schema只保留正文。不会重算碳或重新规划。
- 历史从当前持久化归档读取，不从陈旧缓存兜底；另一writer新提交立即可见，已删消息不会被内存重新显示。缺owner不猜归属，不迁移旧数据。GET路径解析去除query并拒绝多余/编码分隔段。

## 验证与计数

新增tests/test_history_readonly_loop10.py展开**35项**：真实隔离正常STM、只读authorizer/无活跃时间改写、身份/ID/归属、缺DB/旧schema/损坏JSON/大小限制、陈旧缓存/删除/owner变化、旧文/旅行/家庭卡/内部字段/URL/省略标记、列表顺序和范围、三个实际路由及独立进程禁止main/core/LLM/嵌入导入。新专项与既有polling/history组合**66通过，3.53秒**；后续修改独立进程夹具加入presentation，也在最终候选通过。既有列表测试的mock改为新的读适配器，另有真实隔离库路由用例，未仅靠mock验收。

actual-release独立候选累计**28个应用文件、12个新增应用文件**；其他源码/web/config/plugins/knowledge_base来自实际release，没有复制生产data。43模块**1040个不同用例**；第一次受限运行**1033通过、3失败、4跳过，93.06秒**。两条失败明确WinError10013（127.0.0.1连接被沙盒拒绝），第三条本地饱和测试worker未进入；正常申请本地HTTP验收权限后，同样3项、无代码修改，**3通过，2.91秒**。按相同classname/name核对，最终不同用例**1036通过、4跳过**；原XML和3项复查XML分别保留，未重写JUnit、未将重跑相加。4跳过仍是旧1高德/3Jev真实可选项，52条既有utcnow告警；loop新增专项累计269项。

新增真实Edge脚本通过本地HTTP直接连接本轮实际历史路由与隔离SQLite，handler.agent访问即失败；静态页面/卡片是限定候选，地图底图为合成SVG，外部请求全部阻断。**10组检查通过**：刷新空白/不自动拉历史、手动本人列表、真实POST历史、两处公共点、家庭卡、真实GET及忽略自报身份、他人404、内部元数据不出wire、零chat POST、320/390/1280无溢出。32次本地资源/API请求，真实provider0；390截图已目视，家庭卡正常。它不声称地图底图是真实provider或节能收益实测。

主要命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_history_readonly_loop10.py tests/test_chat_polling.py tests/test_conv_history_cancel_stream.py -q --junitxml=.dev-run/architecture-loop10/history-initial.xml
.venv/Scripts/python.exe .dev-run/architecture-loop10/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop10/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop10/run_history_ui.py
# 以下在candidate目录，正常获准本地HTTP后仅复查三项
D:/green-agent/.venv/Scripts/python.exe -m pytest tests/test_capability_observation_20261031.py::test_real_http_capabilities_and_old_ready_while_agent_is_starting tests/test_chat_concurrency.py::test_server_saturation_rejects_before_spawning_thread tests/test_chat_concurrency.py::test_health_http_is_responsive_when_chat_workers_and_queue_are_full -q --junitxml=../localhost-recheck.xml
.venv/Scripts/python.exe .dev-run/architecture-loop10/archive_evidence.py
```

证据：[结果及不同用例计数](evidence/architecture-loop10/cycle10-result.json)、[首次完整XML含权限失败](evidence/architecture-loop10/candidate-tests-sandbox.xml)、[三项复查](evidence/architecture-loop10/localhost-recheck.xml)、[初始66项](evidence/architecture-loop10/history-initial.xml)、[源码SHA](evidence/architecture-loop10/candidate-sources.json)、[diff](evidence/architecture-loop10/candidate.diff)、[模块集](evidence/architecture-loop10/test-modules.json)、[实际HTTP浏览器](evidence/architecture-loop10/ui/result.json)、[请求类别](evidence/architecture-loop10/history-http.json)、[390截图](evidence/architecture-loop10/ui/history-390.png)、[证据SHA](evidence/architecture-loop10/evidence-sha256.json)。

## 部署与限制

**未部署、未重启、未迁移生产schema、未改线上域名/数据目录/端口/隧道/网络/配置。** 28项工作区/候选SHA相同，actual-release路径及目标SHA等于构建前值。没有生产用户请求、资料外发或新真实provider请求，旧4次额度未复用。当前线上仍为前批已发布修复。

本轮解决显式历史链路冷初始化，不把数据库可读说成聊天/模型已就绪。loop9旧鉴权浏览器一次超时仍未定位；它的独立诊断/两次复查在前轮归档，**不因本轮后端改动宣称修复该前端问题**。A11任务质量/稳定性门禁和限定发布仍未完成；其他领域完整命令产物/共同执行、A03跨库协调/全provider预算/未完成业务恢复/保留治理等仍待推进。

回退只撤本轮只读模块和三处路由接线，无数据变更需逆迁移；不删除消息、命令或Run。下一单元继续任务质量门禁与剩余共同领域生命周期，准备具体合成真实JSON验收载荷/脚本后再申请新预算；保留20题先审及实测边界。心跳ACTIVE，11项未整体验收，无当前必须用户操作项。
