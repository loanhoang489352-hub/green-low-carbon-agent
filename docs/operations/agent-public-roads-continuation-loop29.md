# 第二十九轮：当前公共行程的显式缺路继续

2026-11-02，Asia/Shanghai。依据[先行设计](../design/agent-public-roads-continuation-loop29.md)、loop25–28及[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，37新增专项及完整候选、独立定向检查通过；未部署，A03/A09及11项未整体完成。** root为唯一主执行；两个实现子任务及一个独立审查只跑各自窄测，没有重叠完整架构执行。

## 实际改动

新增road_continuation模块。仅严格plan_action.type=travel_roads_continue、完整公共引用和固定消息“补查当前行程未核验的公共路段”启动；要求显式当前conversation_id、不能start_new或附location/自由新约束。JSON/SSE/jobs共用校验，补路跳过位置补全；原登录归属、个人key与队列门禁保留。客户端不能传点、坐标、道路或新预算，未知动作继续按原规则拒绝。

source resolver单mode=ro/query_only/BEGIN核对owned当前active travel、可选state revision、来源终态Run、原final hash/receipt/采集链接及全部locator身份。同task/version已有更新final也拒绝旧引用；从同事务当前task、已核验原采集重投影并重编码比较原绑定hash，不能仅比较task.version。reader不构造agent/writer或DDL，错误固定拒绝；handler.prepare在工具前再次核验，末端仍由原CAS拒绝并发提交。

范围限完整规范structured proposal、全公共点已核验且无候选预览/缺点/未计划日、原位置与名称/城市/day_signature相符、原REUSE_SECONDS窗内、总点≤8且原相邻需求≤4段、至少一段未verified。杭州/杭州市沿原_city同城合同核对，保提供商字符串。legacy/mixed、过期/未来时间、容量超限、相邻相同ID、已全部完成等拒绝；不重新生成候选或调整阈值/排序/配额。

专用itinerary_road_continuation控制规则在generic任务编辑前返回原task副本；task_id/version、goal/updates/proposal/确认值/偏好保持。handler复用原proposal渲染，generation=reuse，关闭自动和直接revise；新Run使用原_Budget/_route、原45秒子预算及父Run的工具/HTTP/取消合同，仅补原缺/未verified相邻路。保全部原点、日观测时间和原verified道路的完整值，重复非相邻ID按位置保留，不拼接道路、不刷新旧时间。

旧点/路不发本轮on_evidence；只有实际新完成并通过公共codec的道路进入原采集回调，not_loaded/预算停止/意外异常卡片不伪装新完成证据。coverage区分reused_places/reused_legs/queried_legs/new_legs，最后一项只计新verified。personalization.road_continuation保安全base_ref和上述计数；原guarded final save产生新snapshot/ref，原STM、history和command canonical/hash保存/重放。重复command不发请求；新的partial final使旧base_ref失效，用户须显式提交最新引用。跨库非原子、delivery unknown不变，公共hash不冒充完整proposal/PlanArtifact绑定。

## 验证与失败留痕

- 修前2例真实增强入口/任务上下文均失败。首26项17通过9失败：8个正常来源被城市精确字符串误拒，1个预算夹具把command嵌进已有Run，被原CommandConflict正确拒绝。补设计沿旧_city修正城市；下一26项25通过1同夹具失败，夹具改为无command的显式父Run后扩展36项全部通过。
- 增加真实本地HTTP后首37项35通过2夹具失败：误在helper换了job store导致轮询另库；HTTP测试漏恢复仅本地create_connection且清理变量受旧加载模块影响。只修测试夹具，地址守卫只允许127.0.0.1；随后原JSON/SSE/jobs与真实HTTP4项复查通过。
- 319项正式相关首轮318通过、1个既有loop25子进程测试失败（期望running实际done）。原码单例及冻结loop28候选各1通过，确切失败调度未捕获。独立EOF对照证明stdin关闭可正常结束旧readline屏障；先补设计并冻结同loop28 SHA旧测试，仅改子进程等待为Event.wait，保留全部原running→interrupted/hash/unknown断言。修后原例1通过，没有改产品journal/owner/终态逻辑，也不把单次失败称生产事故。
- module实现者20项、handler实现者14项最终来源下通过；不把实现者自测称独立质量审查。独立新路径8项通过，含二次核验拒并发暂停、封锁模型/POI/revise、三个入口拒空location、RO事务WAL并发快照、同版本最新和foreign；另2项真实journal/final-save EOF对照通过。独立脚本初2项PYTHONPATH索引错误、再1项父子tempdir不一致导致退出证明守卫拒绝，失败XML均保留后只改夹具，产品来源11项前后一致。

实际主要命令（均只用合成数据库/账号与受控provider）：

```text
.venv/Scripts/python.exe -m pytest tests/test_road_continuation_loop29.py -q --junitxml=.dev-run/architecture-loop29/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_road_continuation_loop29.py -k "json_sse_and_jobs or real_local_http" -q --junitxml=.dev-run/architecture-loop29/http-recheck-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_road_continuation_loop29.py tests/test_domain_handler_loop7.py tests/test_structured_itinerary_loop6.py tests/test_itinerary_revision_loop20.py tests/test_public_plan_snapshot_loop25.py tests/test_public_plan_reference_loop28.py tests/test_public_plan_http_loop27.py -q --junitxml=.dev-run/architecture-loop29/related-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_snapshot_loop25.py::test_process_exit_after_final_cas_preserves_snapshot_before_response_or_run_terminal -q --junitxml=.dev-run/architecture-loop29/process-barrier-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop29/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop29/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop29/run_candidate.py
```

真实HTTP采用原_dispatch与隔离AccountManager实际register/link/login/session，公网polling队列，验证无token/坏token401、另一账号403/异账号轮询404、本人202→GET完成与同command回放；不是stub身份的真实登录声明。普通JSON/SSE另通过真实注册handler。0新真实模型/地图请求，之前4次额度未复用。受限localhost/子进程通过正常require_escalated审查运行，没有审批拒绝或绕过。

## 完整限定候选

实际release叠加49个明确文件（30新增，含2离线evaluation），69个测试模块1886项：**1882通过、4跳过、76既有警告**，286.29秒。本轮37新专项全部在该完整XML中通过，loop新增累计1056；不合并或隐藏首轮失败，不将318+原例修后1称同一次319全通过。

8类任务39条件foundation全部通过，11 model/10 tool admission、65受控transport；contract_passed=true，**release_eligible=false**。这是合成基础合同，不能代替自然人收益、独立任务质量、真实provider、可选Graph/ReAct/检索启动或受管发布。未因完整套通过静默启用Jev/模型/阈值/排序。

4冻结产品输入中core/handler/chat与loop28相同，task_context与实际release相同；旧进程测试与loop28 SHA也相同。其余44前轮来源SHA保持；指定函数/dataclass之外模块AST及原commands/public codecs/presentation保持，只有新增request_location helper。49工作区/候选与原release目标SHA、正式测试/门禁harness/spec/旧codec兼容fixture、独立11来源前后及实现者6/2来源核对。候选脚本只复制实际release公开代码/配置/KB与合成测试，不复制data-prod，未带入其他dirty因子/KB/模块。

汇总：[cycle29-result.json](evidence/architecture-loop29/cycle29-result.json)，[完整XML](evidence/architecture-loop29/candidate-tests.xml)，[本轮37例](evidence/architecture-loop29/new-tests-from-candidate.xml)，[foundation](evidence/architecture-loop29/task-gate-report.json)，[兼容检查](evidence/architecture-loop29/compatibility-check.json)，[独立审查](evidence/architecture-loop29/independent-audit/independent-review.md)，[证据SHA](evidence/architecture-loop29/evidence-sha256.json)。原失败、EOF机制对照与测试屏障diff均保留，不从测试耗时差异推导性能或质量收益。

## 部署、回退与未完成

本轮未部署/生产迁移/重启/真实外部服务。实际release仍20261013-002655-93aa2b、data-prod、8001，greenagent.top/命名隧道/网络与受管限制保持。仅在实际release叠加明确候选，不把其他dirty因子、KB或模块整包发布；剩余受管重启额度不使用。回退限本轮4既有产品来源+新模块/控制动作及必要测试，不删除既有Run/快照/观测/消息/命令释放重试。

此为全点已核验后的公共缺路继续，不是通用中断业务恢复、完整可行性、保留/删除/跨库交付或完整PlanArtifact/profile/wiki/Decision/统一视图。自然人收益未实测，测试数量/耗时不作用户收益结论；旧auth及家庭模型前异常延迟未定位。其他领域、完整门禁和限定发布仍待。KB K1–K4已批范围可准备，未批标签/模型/扩展轴/阈值/真实服务/发布按具体表格先审；11项未完成，心跳ACTIVE。
