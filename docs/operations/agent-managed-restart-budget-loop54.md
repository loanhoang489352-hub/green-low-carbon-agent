# 第54轮：未知应用重载预算拒绝控制

日期：2026-11-09。对应[设计](../design/agent-managed-restart-budget-loop54.md)。**已设计、隔离控制器候选已实现并验证；未安装、未部署、未恢复生产STATE。**

## 实际修改与依据

只读确认实际控制器与第52轮候选的restart_app修前AST相同。原代码把缺restarts/server当0，用int接受字符串、布尔或负数；终止应用前的latest重读核对身份/URL却不核对计数。两条修前业务反例真实到达被拒绝的身份探测哨兵，不能把其解释成“已拒绝控制”。

仅改 .dev-run/architecture-loop54/candidate/scripts/public_server.py：

- 新增纯_verified_app_restart_count，要求明确restarts字典及非负真int server计数；bool/字符串/float/null/缺失/非法结构拒绝为原固定PUBLIC_STATE_UNAVAILABLE。不填0、不修值、不引用历史计数。
- restart_app在任何活性/控制动作前取得可信类型计数，原server>=3耗尽上限和正常路径保留。stop_owned_app之前latest重读再次校验计数，且必须与起始计数相同；变化用原state changed拒绝。
- 其余候选AST与第52轮完全一致，身份/同句柄终止、端口、URL、隧道、run/watchdog/原子写入等不改。没有新增重试/维护周期或实际计数修改。

该计数“可核验”仅指字段结构/严格类型与两次观察一致，**不是可信来源或实际额度已核验**。未改变正常run初始/过渡预算发布时序、停止后计数追踪或其他mutator的schema；不是完整STATE合法性与运行期原子控制证明。

## 实际验证

| 命令 | 结果 |
| --- | --- |
| `python -X utf8 .dev-run/architecture-loop54/run_tests.py before-baseline` | 2个真实修前反例失败，40取消选择；3.94秒，未触发真实探测 |
| `python -X utf8 .dev-run/architecture-loop54/run_tests.py candidate-focused` | 42新+第52轮36+原5模块80=158通过，无失败/跳过，23.04秒 |
| `python -X utf8 .dev-run/architecture-loop54/readonly_budget_probe.py` | 实际文件仍1336个NUL/SHA保持，固定PUBLIC_STATE_UNAVAILABLE，零探测/变更；未取得当前活性/身份/预算来源证明 |
| `python -X utf8 .dev-run/architecture-loop54/finalize.py` | 逆AST/目标与6旧模块字节、573既有源码测试及实际控制器、674生产保护指纹、15证据SHA核验通过 |

42新用例涵盖：缺计数/bool两个反例；缺restarts/server、null/数组/字符串/非整数/负数/NaN/Infinity固定拒绝；正常0/1/2只停止原app并保监督器/隧道URL；3及更大数保持耗尽；latest增/减/缺失/坏类型不沿旧预算停止；tunnel重试次数单独变化不影响应用额度；原run/三身份/URL变化仍拒绝；CLI退出1且不泄原文/路径、STATE/STOP/env/data/config不写。

六个旧测试模块均原字节复制到候选执行，未修改其fixture/断言。控制器路径分别显式绑定before/candidate，既有5模块也通过相对路径加载同一候选。两阶段测试网络/真实业务进程创建尝试0；harness Windows元数据查询单独记录且各在最多3次内，不作为运行监督器/应用/隧道探测。没有重试先前被自动审批限制的可选监听进程族核验。

只读真实输入复核仅调用read_json与新纯计数检查，所有活性/控制/写函数拒绝哨兵保护；损坏文件字节前后相同。没有归档raw state、日志、生产数据库、密钥或用户内容。坏状态原因仍未知，语法检查不能恢复计数。

## 状态、回退和后续

实际scripts/public_server.py与正在运行的监督器未加载此候选，生产旧行为仍未修复；第52轮守卫也仅本地。未发布/维护/停止/重启、修改网络或迁移生产数据，greenagent.top/data-prod/8001/同名隧道保持。真实模型/地图请求和新费用0。

本地回退仅放弃54候选和新测试，不回退第52候选、历史专项或其他dirty工作。后续先取得当前归属/可信元数据和具体受管恢复方案；不能用2/5历史值造STATE、改计数或扩大旧D2。上线前仍要限定候选、SHA、备份/回退与完整协议依赖门禁。

此轮补A03预算未知拒绝与A11控制前快照门禁，不关闭11项或automation。Run/job跨库/保留闭包、等待解决关联、独立质量、检索/Jev先审、真实服务新预算、地图授权与自然人测量依赖仍保留，release_eligible=false，automation ACTIVE。

证据：[总结果](evidence/architecture-loop54/cycle54-result.json)、[候选差异](evidence/architecture-loop54/candidate-changes.diff)、[只读真实输入](evidence/architecture-loop54/readonly-real-budget.json)、[SHA索引](evidence/architecture-loop54/sha256.json)。
