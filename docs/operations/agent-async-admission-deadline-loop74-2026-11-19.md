# 第74轮：异步模型准入截止点

状态：已设计、已实现、已验证、已部署。A03统一预算/取消和A11验收的局部切片，11项整体未完成，automation继续。

## 问题和限定实现

承接第73轮同步模型守卫，先写[设计](../design/agent-async-admission-deadline-loop74-2026-11-19.md)，再改唯一产品文件 `src/agent/llm_async.py`。旧实现create_task后才确定等待期限，子协程只检查整体Run期限；事件循环排队时，本次调用期限已过仍可能执行SDK。原生时限也未扣除排队时间。

现在在预留容量和create_task前确定截止点；子协程先检查Run取消/期限/日志，再检查本次剩余时间，SDK获得扣除排队耗时后的时限，调用方等待复用同一deadline。沿既有LLM_WAIT_TIMEOUT及真实task结束回收槽位，不退款逻辑调用次数；无Run、重试次数、同步和流式路径保持。已启动SDK仍合作式取消，未新增迟到用量或费用账本。

本轮早期只读调查RunJournal和恢复协议后，未混入尚无确定反例的读取修订。子代理因账户配额失败，主代理继续完成实现、复核及测试；不声称完成独立代码审查。

## 可复核测试

实际release804清单派生候选，其他803文件保持；测试使用真实asyncio任务、call_soon控制调度及仅替换本模块的虚拟时钟，不更改事件循环真实时间。合成SDK及隔离SQLite，空env，外部连接禁止。最终审计1743次合成数据库连接、0越界、0网络尝试、53次Windows标准库唤醒socketpair。

|阶段|结果|说明|
|---|---|---|
|before实际旧源|9项，5失败/4通过|两种到期边界仍启动调用；三个正常结果/异常路径未扣排队时长|
|final首候选|357项，356通过/1失败|新增9项全过；旧异步重试测试混用真实/虚拟时钟|
|final2最终候选|357通过，0失败/跳过，1旧警告|9项新增、348项既有，固定完整节点集合|
|publisher工具合同|8通过|成功、安装失败恢复、加载失败回退、外来实例/未知SHA拒覆盖、控制器消费时身份变化、完整证据与缩小集合拒绝|
|发布后本机/官网|4通过，均HTTP200|系统curl读取ready/health，验证JSON语义|

新增测试覆盖等于/超过期限、合法排队剩余0.75秒、成功对象和ValueError/TimeoutError原对象、Run取消与整体期限优先、无Run原timeout、create_task失败及随后容量可用。既有17/18/19/36/48/71/73和14/15/16合同验证合作式取消、未退出任务占槽、重试、同步/流式/异步兼容。

首候选旧测试要求精确timeout=4，实际为3.99994。先补设计留痕，仅给loop15一个异步重试函数绑定原Run虚拟时钟，保留全部47条原assert AST及原参数/次数断言；新增测试独立验证非零排队耗时。原失败报告和前后测试副本保留。旧警告是家庭planner的datetime.utcnow弃用，与本轮无关。

主要命令（D:\green-agent）：

```powershell
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/build.py
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/run.py before
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/run.py final
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/run.py final2
.venv\Scripts\python.exe -B -X utf8 -m pytest .dev-run/architecture-loop74/test_reload.py -q -p no:cacheprovider --basetemp=.dev-run/architecture-loop74/publisher-pytest --junitxml=.dev-run/architecture-loop74/publisher.xml
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/reload.py prepare --source-sha 85286f549c25a26307120c3b0569a4c14e325ae4052ff662f820fedd02b950af
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/reload.py apply --source-sha 85286f549c25a26307120c3b0569a4c14e325ae4052ff662f820fedd02b950af
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/probe_curl.py
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop74/finalize.py
```

原before需用归档旧源及当时测试重建，最终候选不能直接冒称旧源反例。final2节点SHA为 `8e4de3d17a4a1152aae4a3570f280cbb6e3e190401c33128ba92f41d9f4aaad5`，prepare/apply均核测试、源及非目标，拒绝缩小回归。

## 发布、探活失败与回退

2026-11-19 05:52（北京时间）在正常自动审批下，仅更新现有release的llm_async.py与manifest，并通过原 `restart_app` 加载一次。当前用户授权包含修复上线，不另增维护批准，不重启监督器或隧道，不手改计数。

- release `20261115-005155-d2e329`：804清单全核验，803非目标及5项配置/指针/控制器保护SHA保持，包含71/72/73及B2成果。
- 旧源SHA：`cdc6f7631f98b8df806f652b62d3eabd9080c92df771dc7c5b94a483dab52029`。
- 新源SHA：`85286f549c25a26307120c3b0569a4c14e325ae4052ff662f820fedd02b950af`。
- manifest SHA：`39bab0483759e9fa0755aaa298be7f2f456fb40b68f94746700274007a7397f0`。
- 源及manifest备份在 `.dev-run/architecture-loop74/publication/`；17库SQLite backup/quick_check通过，仅保留 `data-prod/.maintenance-backups/architecture-loop74-20261119/` 私有目录，没有迁移或业务数据修改。
- 原run `8e553194899e46e18aa881a24638bb95`、监督器44828、隧道10500保持；应用42296→29780，server0→1、tunnel0。发布加载1次、回退0。保留greenagent.top、8001、data-prod、命名隧道和网络配置。
- 执行前核无持久非终态stream记录及无并行发布，但此快照不是全HTTP原子停写锁。预留最多一次回退加载，未知SHA/外来实例拒绝覆盖；受管状态无法证明安全时不强制恢复或二启。实际未触发回退。

上线前Python客户端两轮公网检查并非全过：首轮ready为URLError、health为TimeoutError；次轮ready200、health仍TimeoutError。本机两轮均正常。一次内联诊断因引号SyntaxError未发请求，改用文件脚本后DNS解析成功、ready200；再用系统curl对官网health只读检查，HTTP200且ok/health.status=ok核验通过后才执行发布。没有推断为域名过期，也没有关闭TLS或调整代理/DNS。失败记录保持。

发布后使用系统curl核验本机与官网ready/health四项全部200；官网ready耗时较长但在20秒限内完成。只能证明这些时点可达，间歇性公网延迟/超时原因未查明，不宣称网络稳定性问题已修复。此后不重复加载或调整网络。

## 证据与未完成项

[52项SHA证据](evidence/architecture-loop74/artifacts-sha256.json)、[结果索引](evidence/architecture-loop74/summary.json)、[最终357项](evidence/architecture-loop74/final2.xml)、[发布回执](evidence/architecture-loop74/result.json)、[说明](evidence/architecture-loop74/README.md)。保存前后产品和测试、真实失败、隔离审计、备份状态、SHA、发布工具和探活结果；没有原始用户对话、定位、密钥或生产数据库正文。

所有真实模型/地图请求为0。同步与异步准入切片已上线；完整Run/STM跨库恢复、流式生命周期剩余边界、迟到用量与独立任务质量仍需继续，不能用357项工程合同代替模型效果或自然人收益。检索/Jev先审及真实服务新增载荷/预算约束保持，11项和心跳继续。
