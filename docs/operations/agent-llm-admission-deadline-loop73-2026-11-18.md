# 第73轮：同步模型准入与等待截止点

状态：已设计、已实现、已验证、已部署。关联A03统一预算/取消和A11任务门禁的局部切片；11项整体未完成，心跳继续。

## 问题、方案与实现

先写[设计](../design/agent-llm-admission-deadline-loop73-2026-11-17.md)，以实际release的 `src/agent/llm_wait.py` 为基线。旧版在线程提交之后才计算等待截止点；调用方和工作线程延迟调度时，即使本次等待期限已过，只要整体Run仍有效，SDK仍可能启动。进入等待较晚也会重新获得完整时长，SDK timeout未扣排队耗时。

仅修改该产品文件：同步请求提交前生成单调时钟截止点，线程在复制的Run上下文内先检查取消/整体期限/日志，再检查本次截止点；调用方等待共享该截止点，原生SDK收到剩余时长。超时沿既有LLM_WAIT_TIMEOUT，逻辑调用次数不退款，在途槽位直到真实Future退出才释放。无Run直接调用、流式每次pull/close和异步合同保留，不修改模型、重试上限、配置参数或排序。

这一设计承接第71轮工具线程准入守卫。没有尝试强杀已执行的SDK，也没有扩大到迟到用量/费用账本。

## 测试与失败过程

使用实际线程池、Event控制调度、独立虚拟单调时钟及合成SDK。Run时钟与真实线程同步独立；隔离SQLite、空env、离线环境。最终审计1732次合成数据库连接，数据库越界和网络尝试均0；44次Windows标准库唤醒socketpair不属外部请求。

|阶段|结果|依据|
|---|---|---|
|实际旧源before|18项，6失败/12通过|4项到期或精确等于deadline仍启动SDK；2项未扣排队时长|
|首候选final|348项，338通过/10失败|新增18项全过；10项loop15旧测试混用虚拟Run时间和真实等待时间|
|最终final2|348通过，0失败/跳过，1条旧警告|相同节点集合，18新增和330既有合同|
|初次维护演练maintenance|6通过|合成控制器成功、安装失败、启动前后失败、外来run和stop读取时身份检查|
|最终发布工具publisher2|10通过|包含上述6项及4项固定验收集合正反例，不重复相加|
|实际服务前后核验|8项通过|本机及greenagent.top的health/ready，发布前4项、发布后4项均200|

18项新增覆盖调用方尚未开始等待/已经等待两种顺序，过期/相等边界、合法排队扣减、成功/原ValueError/原TimeoutError对象、Run本地/持久取消、整体期限、日志读取失败、调用方先超时、真实SDK退出后容量释放、无Run兼容、流式多段不套用总超时、提交异常释放。

首轮10个旧失败保留原报告；三个旧测试函数的精确timeout断言原为4、2、0.5，新实现扣除了真实排队的微小时间。先补设计，再将这三个函数的等待时钟绑定到各自原虚拟Run时钟；不放宽断言、不取消测试。独立复查确认全部47个原assert AST完全相同；新增用例独立验证非零排队扣减。唯一旧警告来自家庭规划datetime.utcnow弃用，本轮未修改。

独立审查指出发布工具原先只检查18个新用例属于final，可能漏掉旧回归。发布前已固定348节点及其SHA，固定before18项/6失败；真实evidence函数的正对照、仅18项、同数量替换节点、baseline失败数变化四项均通过。发布prepare/apply重核测试、目标和候选非目标SHA。

主要命令（D:\green-agent，项目虚拟环境）：

```powershell
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/run.py before
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/run.py final
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/run.py final2
.venv\Scripts\python.exe -B -X utf8 -m pytest .dev-run/architecture-loop73/test_maintenance.py .dev-run/architecture-loop73/test_evidence_gate.py -q -p no:cacheprovider --basetemp=.dev-run/architecture-loop73/publisher2-pytest --junitxml=.dev-run/architecture-loop73/publisher2.xml
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/maintain.py prepare --source-sha 8d70ddc77dae9f3a387ad4b131ecff790d481ebfa3410ce69707f8b616482d81
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/probe.py
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/maintain.py apply --source-sha 8d70ddc77dae9f3a387ad4b131ecff790d481ebfa3410ce69707f8b616482d81
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/probe.py
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop73/finalize.py
```

before须使用归档旧源和原测试快照重建，不可直接拿最终候选重跑后冒称修前结果。final是明确保留的失败阶段，只有final2作为发布依据。

## 限定发布与回退

2026-11-18 04:43（北京时间）受管发布成功，04:44发布后四项健康核验完成。用户既有授权包含本次限定上线，正常require_escalated审批通过。共享另一画像专项处于idle，当前心跳未启动重叠执行。

- release：`20261115-005155-d2e329`，804清单文件逐项核验，仅更新llm_wait.py及其manifest条目。
- 旧源SHA：`781f89afafa44fedf9919c5bfdcc961bf4bfb054f1998262472092b454c21df3`。
- 新源SHA：`8d70ddc77dae9f3a387ad4b131ecff790d481ebfa3410ce69707f8b616482d81`。
- manifest SHA：`21de0e641363f1a45b9f91263f28824e84cab122f3c186b8b8d6d247b1d88a65`。
- 803非目标保持，包括第71工具守卫、第72验收绑定及B2画像专项。5个配置/指针/控制器保护SHA保持；未整包发布dirty工作。
- 源和manifest备份位于 `.dev-run/architecture-loop73/publication/`。17库通过SQLite backup及quick_check，实际备份仅保留 `data-prod/.maintenance-backups/architecture-loop73-20261117/`；不外发、不复制进论文证据。
- 旧run `c858afa9b019435fbe9e5f159ee8a059` 已使用2/3应用加载，无法同时预留发布和回退。按照设计由原控制器停止原实例、核归属/端口退出，再创建新受管周期，未手改计数或控制器。
- 实际维护启动1次、回退0次。新run `8e553194899e46e18aa881a24638bb95`，监督器44828、应用42296、隧道10500，server0/tunnel0。域名greenagent.top、data-prod、8001、同名隧道和网络配置保持。新应用从该release启动，本机与公网ready/health通过；未发送模型/地图/路线请求。
- 失败方案限定最多一次受管回退启动；拒绝未知SHA和外来run，启动后尚未发布owned STATE则不盲目二启，防止叠加进程。实际未触发。

本轮未迁移schema或改业务数据；数据库发生的操作为私有备份及原服务运行。维护前stream_runs无持久非终态记录只是快照，不宣称原子停止所有HTTP接收，在途请求可能需重试。

## 证据、局限与下一步

[49项证据SHA索引](evidence/architecture-loop73/artifacts-sha256.json)、[结果与限制](evidence/architecture-loop73/summary.json)、[最终348项](evidence/architecture-loop73/final2.xml)、[发布回执](evidence/architecture-loop73/result.json)、[归档说明](evidence/architecture-loop73/README.md)。保留前后源、测试快照、差异、失败报告、边界审计、工具和发布前后健康记录，没有密钥、私有对话/定位或生产数据库内容。

本轮证明同步等待截止合同及限定发布，不等同真实provider质量或自然人收益。已经执行的SDK仍合作式停止，槽位等待其真实退出；迟到用量记录、完整Run/STM跨库恢复、端到端任务质量和其他11项验收继续。检索/Jev参数先审及真实模型新增载荷/预算审批仍保持；不关闭automation。
