# 第80轮：任务状态提交前取消与期限检查已上线

日期：2026-11-24启动，2026-11-25 02:43（Asia/Shanghai）完成发布。关联A03持久Run/版本/统一取消预算与A11验收门禁。

**本切片已设计、已实现、已验证、已部署；11项整体仍未完成，心跳保持。**在SQLite写入期间取消或耗尽预算后，尚未提交的任务状态、revision及同库回执现在一起回滚。已提交历史和无Run兼容路径保持。

设计见[第80轮方案](../design/agent-state-commit-cancellation-loop80-2026-11-24.md)。[机器摘要](evidence/architecture-loop80/result.json)和[53文件SHA清单](evidence/architecture-loop80/sha256-index.json)保存实际结果；生产数据库未进入归档。

## 缺陷与范围

普通 `DialogueStateStore.save` 在事务开始前检查Run，但随后可能等待SQLite写锁。事务内持久回执校验数据库运行状态与持久取消，未覆盖本地取消信号和时间预算；结果可能先提交新状态，外层Run才发现取消或失败。合成真实SQLite写锁竞争复现了此窗口。

仅修改 `src/agent/routing/demand.py`：所有事务工作结束、`conn.commit()`紧前执行已有 `context.budget.check_time()`。不增加冷SQLite连接；原入口owner检查、同事务持久取消检查、公共计划checkpoint及版本CAS保持。检查失败关闭事务并回滚，调用方快照revision/exists不前移；提交后的新信号不追溯撤销。

去掉新增的两行注释和两行检查后，整个模块AST与修前相同。没有修改预算数值、模型、检索、Jev、排序、数据库schema、网络或其他dirty工作。

|对象|SHA256 / 范围|
|---|---|
|实际release|`20261120-222250-7dff60`|
|修前目标|`f006667fb20b1df99d5b27a25c7a7f746c97f35d06dc2178b6967f5dd5f2f6d6`|
|发布目标|`da950fd61ab60f7ef42afbf55d3eeb0dcb12667d7d617b4178e25440a1207d58`|
|修前manifest|`fd6cbf0bc360494eeefe175c123b553ad341ed659191bce447de3465538a04a6`|
|发布manifest|`c6c0a0e4b68e38367b66b19eead09208293f5298464b50bab01139043b14832d`|
|冻结范围|830发布文件；只变1目标，829非目标及5项保护SHA保持|

保护项为 `.env.prod`、release指针、network.json、cloudflared配置及第79轮控制器。两源天气修复已在本轮实际基线内保留。实际release已有Run/command/共同领域依赖，不再依据旧58/61轮“缺模块/未部署”描述重新上线旧包。

## 测试与失败留痕

所有行为测试运行在实际release冻结副本，强绑定加载路径、源SHA、测试SHA及固定节点集合；隔离临时数据、禁外网，不加载生产env/账号。旧8个测试模块源码保持。

|阶段|真实结果|解释|
|---|---|---|
|初轮before / final|旧源29失败11过；候选21失败204过|候选19项因代理连接漏转发row_factory，2项因未复制旧25轮codec夹具；保留日志/XML|
|最终before2|40项：22失败、18通过|同一40新增节点确认旧源晚提交反例|
|最终final2|225通过，0失败/跳过，3警告|包含40新增及185旧合同；不能再与40相加|
|发布/回退工具|29通过，0失败/跳过，1警告|正常发布、故障恢复、拒绝未知实例及证据集合漂移|

代理只补row_factory属性转发，新增测试35条原assert AST保持；旧codec按原SHA `0f672b9eb5eb7a037c7e548992bc6344857135b04724cec28fc0a6bd7730dffd`复制，旧测试未改断言。最终新增测试SHA `1c3383c846eafe4d1cdcbb1fa93ef31127f3158965853d52df7134a009a5e3bd`。初轮夹具错误不能包装成产品回归，也未删除初轮记录。

40项覆盖新增/更新、guarded快照/legacy字典、有/无journal、正常/取消/精确到期、回执写后停止、真实SQLite持锁、初始已停止、CAS冲突、原异常保留、提交后信号及无Run兼容。以冷读的状态、版本与回执验证，不只核调用次数。最终修前/候选分别327/7807次合成SQLite连接，外网及数据库越界尝试均0。警告为禁插件后的asyncio_mode配置及旧utcnow弃用，未掩盖失败。

发布工具演练只操作合成文件与假控制器：备份失败不改源；源或manifest写失败恢复旧字节；重载失败可验证身份时最多再加载1次回退；外来run、隧道变化、未知源SHA、额外自主重载与在途流均拒绝继续。停机前两次控制器STATE读取核身份/计数，原子写验证fsync/replace失败时旧文件保留。应用持续不就绪时保留失败而不强制控制，不能宣称无条件自动回退。

实际命令从仓库根执行：

```powershell
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop80/run.py before2
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop80/run.py final2
# PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
.venv/Scripts/python.exe -B -X utf8 -m pytest .dev-run/architecture-loop80/test_publish.py -q --junitxml=.dev-run/architecture-loop80/publication-tests.xml --basetemp=.dev-run/architecture-loop80/publication-test-temp
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop80/seal.py
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop80/publish.py prepare --run-id 422191e3e2434391aab791178b7ad6d0
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop80/publish.py apply --run-id 422191e3e2434391aab791178b7ad6d0
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop80/close.py
```

before2/final2及封存/发布结果独占创建，复现实验应使用新输出目录；不能重跑覆盖本次证据或再次apply。本地prepare与seal最终只读核验曾并行结束，均成功；实际apply在两者完成及前置健康通过后才执行，没有并行维护。

## 发布与上线核验

沿用用户11月14日相关操作及11月15日修复需上线授权，经正常自动审批执行。封存34个验收文件，发布前核829非目标/5保护、三进程身份、server计数0及无活动流；17库SQLite私有备份quick_check全部通过。备份在 `data-prod/.maintenance-backups/architecture-loop80-20261124`，逐库一致而非跨库原子快照。唯一源与manifest原子替换后受管应用重载1次，回退0次，没有停启监督器或隧道。

|时间（Asia/Shanghai）|结果|
|---|---|
|11月25日02:42:40–44|发布前本机/官网ready与health共4项HTTP200、语义通过|
|02:43:21|发布回执：新应用就绪、目标SHA及保护核验成功|
|02:43:39–41|发布后本机/官网同4项HTTP200、语义通过|
|收尾|830manifest实际字节、829非目标、5保护、53归档及运行身份复核|

原run `422191e3e2434391aab791178b7ad6d0`、监督器29396、隧道7408保持；应用13888→11096，server计数0→1，tunnel保持4。隧道在本轮prepare之前已自行变化至计数4，此前观察到计数2；属于不同时间观察，不归因于本次发布，也不声称网络原因已解决。重载期间旧应用退出记录exit_code=1/stop_requested=false是此次受管restart-app期间观察，不另称已证实的新自发崩溃。

域名greenagent.top、data-prod、8001、同名隧道及网络配置保持。共8次健康探针只保存状态/长度/判定，没有响应私有正文；新真实模型/地图/天气请求均0。上线可达性不是新的真实模型任务质量或自然人收益验证。

独立只读复核确认40/225节点、初轮夹具原因、35原断言、源逆AST及发布前保护SHA；未发现补丁/回归阻断。另一子任务额度失败后的发布工具由主任务补齐并实际29项演练，不冒称未完成子任务已验收。

发布后同一只读审阅者复核53个归档SHA、验收绑定、830清单仅单目标变化、8探针先后顺序及受管身份/计数，结果全部一致；未发现归档记录错误。隧道计数4与重载期间exit_code=1均按实际时点单列。

## 未完成项与下一轮

A03 Run与STM跨库恢复、已执行SDK合作式停止及A11完整任务质量仍待，其他领域/真实住户与用户先审检索/Jev条件继续。历史“未部署”记录按各轮时点保留，当前事实以最新release与发布回执为准；11项不因本次测试或运行次数而完成。

本轮额外只读源码审查发现命令账本已封存status/owner_epoch与Run不一致时，POST重放与GET查询的拒绝语义可能不同：`commands.py` 的 `_verified_result`/`complete` 路径需要单独合成复现、事务条件更新及兼容修复。实际源SHA `866f8d18f742b5e253a789bb3bf5eae6551e9cb63b4dd3da2705f0757fe54e74`；审查仅有内存SQLite函数实验，尚未建立该项正式测试或生产发生证据，**没有在第80轮修改该模块**。下一轮优先验证此可独立验收缺口，保留claimed旧格式合法修复路径。
