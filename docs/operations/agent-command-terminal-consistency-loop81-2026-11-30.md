# 第81轮：命令终态回放一致性修复，已验证待发布

日期：2026-11-25开始，11月30日接续归档。关联A03幂等/持久Run及A11验收门禁。

**已设计、已实现、已验证，尚未部署。**新增131节点在旧源有75失败、56通过；实际release派生候选共341项全部通过，发布工具29项通过。当前仅本地prepare，无生产源码替换、数据库备份或应用重载。接续发现另一活动会话正在准备服务恢复与旅行规划发布，本轮不启动重叠维护。11项整体仍未完成，心跳保持。

设计见[第81轮方案](../design/agent-command-terminal-consistency-loop81-2026-11-25.md)，[机器结果](evidence/architecture-loop81-pending/pending-result.json)及[40文件SHA清单](evidence/architecture-loop81-pending/sha256-index.json)记录真实阶段。证据目录的pending明确表示没有生产发布成功回执。

## 问题、修复与边界

原命令账本complete允许把已封存done/partial/waiting_user改写为另一正常Run终态；POST归档回放只校Run正常终态，未核对命令终态与owner_epoch。GET已拒绝终态冲突，但同样未拒绝正常终态的epoch错配。属于持久不一致时的防护缺口，已用合成真实SQLite复现；没有读取生产用户原始对话或证明该异常曾发生于自然用户。

仅修改 `src/agent/commands.py`：

- `_matching_completion`共用于GET、POST归档验证和complete；要求Run正常终态、双方非空字符串owner_epoch相同。旧claimed仍可恢复，已封存则必须终态相同且有摘要。
- complete摘要参数严格64位小写hex；在BEGIN IMMEDIATE后读取当前命令和Run。已经一致时不执行UPDATE；仅claimed允许补齐且要求rowcount=1。
- 装饰器两处complete传递刚验证的命令身份与Run终态快照，在事务内重核user、command、token、request_hash、owner_epoch、run、conversation和终态。验证后两行同时漂移仍拒绝；已封存不能反向变回claimed后被自动修复。
- 合法claimed被另一调用补齐到相同终态/摘要可以幂等返回。双方同一历史epoch无需等于当前进程；旧两参数complete保留，但只能基于当前事务绑定，不冒称拥有调用方未提供的历史快照。

保留现有账号/会话隔离、归档标记与body/hash校验、取消/失败/中断优先级、公开字段过滤。GET不修数据，冲突POST不发正文、不重新执行工具或模型。未修改schema、生产数据、检索参数、Jev、预算值或排序。直接complete依赖可信内部调用方提供已验证摘要，不替代完整STM内容验证；整套跨库恢复仍未闭合。

## 基线与测试证据

|对象|核验值|
|---|---|
|实际release|`20261120-222250-7dff60`|
|旧commands.py SHA256|`866f8d18f742b5e253a789bb3bf5eae6551e9cb63b4dd3da2705f0757fe54e74`|
|候选SHA256|`f6ddbd8ac10b8e036775478c4a93ce15d419313bb3c3afd4ccbe061059d32e7a`|
|基线manifest SHA256|`c6c0a0e4b68e38367b66b19eead09208293f5298464b50bab01139043b14832d`|
|新测试SHA256|`bdd9998de697b6e16c7873f9bdb815f4ff8190153027afcf583763217fe0dc85`|
|范围|830清单、单目标，829非目标/5保护保持；25原函数AST保持，4原函数修改及1纯函数新增|

第80轮demand.py与此前天气两源均已纳入基线，未覆盖其他dirty工作。正常、边界、异常以及真实SQL锁等待均使用独立合成数据库、实际STM归档和轻量装饰器重放。旧10测试模块源码SHA保持，候选导入路径/SHA及节点集合固定。

|阶段|结果|说明|
|---|---|---|
|旧源before|131项，75失败/56通过，1配置警告|失败均保留XML/日志|
|候选final|341通过，0失败/跳过，2警告，64.61秒|含131新增+210旧合同，不与131重复相加|
|发布工具|29通过，0失败/跳过，1配置警告|重新绑定本轮单目标后的合成演练|

75个失败按用例族：正常终态六种错配的POST/complete 12、epoch不同或空30、封存摘要缺失9、旧claimed非法摘要7、验证后绑定漂移8、三终态降回claimed 3、真实锁等待后状态/epoch改变4、另一个done降回claimed回归1、触发器忽略更新未检rowcount 1。后一个done回归与三终态矩阵有场景重叠，131是节点数，不称131种独立业务情景。GET原有状态冲突拒绝等正常合同在旧源已通过。

正常12组合涵盖三终态×claimed/已封存×当前/历史epoch；覆盖摘要、用户、会话、Run缺失或非正常、重复完成不写、并发合法补齐、异常无正文/无业务执行。4项SQLite锁等待通过事件观察BEGIN IMMEDIATE抵达、另一连接提交变化后再冷读证明拒绝，不靠长sleep猜时序。

修前/候选边界记录分别2127/10793次合成SQLite连接，数据库越界及外网尝试均0；候选1次loopback wakeup socketpair用于事件循环唤醒，不是外部服务请求。警告为禁插件后的asyncio_mode配置，以及旧家庭规划utcnow弃用。部分历史测试创建合成子进程；数据与路径仍在隔离目录，不导入生产env或生产用户数据库。

执行命令（仓库根）：

```powershell
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop81/run.py before
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop81/run.py final
# PYTEST_DISABLE_PLUGIN_AUTOLOAD=1，PYTHONDONTWRITEBYTECODE=1
.venv/Scripts/python.exe -B -X utf8 -m pytest .dev-run/architecture-loop81/test_publish.py -q --junitxml=.dev-run/architecture-loop81/publication-tests.xml --basetemp=.dev-run/architecture-loop81/publication-test-temp
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop81/seal.py
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop81/publish.py prepare --run-id 422191e3e2434391aab791178b7ad6d0
.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop81/archive_pending.py
```

测试日志、封存和prepare均独占创建。不得覆盖既有证据重跑；复现实验需新输出目录。32个发布验收artifact已绑定SHA，后续40文件归档含原源、候选、全部测试报告、边界与本地prepare。未执行apply；本轮真实模型、地图、天气及公网健康请求均0。

## 尚未部署的具体原因与接续

11月30日读取同项目会话状态后发现另一会话 `01a227fe-a2b1-7a30-8521-bd0102d1cfc6` 正在旅行规划修复、实际服务恢复和发布准备，active/waitingOnApproval。其报告当前服务未就绪，正在核停止记录、8001及原进程；本轮没有独立探活，不把该会话的观察当本轮已证实恢复结果。

本地prepare此前已核旧源、830清单及5保护，保存原源/manifest和磁盘STATE快照；原server11096/计数1、隧道12312/计数7、run422191e3e2434391aab791178b7ad6d0。该STATE的updated_at为11月29日，**不是当前进程活性证明**。本轮没有生产attempt回执、17库备份、重载、回退或上线健康证据，因此不能称已部署。

沿用用户已有发布授权，不再索要相同批准。待另会话维护完成，先读其operations/发布回执与当前release，保护其修改；当前prepare不得直接复用。若基线变化，保留原证据并另冻结单目标候选/manifest/非目标/SHA，依赖变化则重跑相关合同；核实际运行身份与预算后，正常自动审批执行一次受管发布、预留一次失败回退。若当前实例停止，由维护所有者处理，不能并行开启另一恢复。未知实例/源码/预算拒绝操作，不伪造新周期或绕审批。

设计初审已指出历史epoch兼容和跨验证阶段漂移问题，均进入实现与真实测试。早先两个子任务因平台额度中断，主任务完成补充测试与封存；不得把额度失败当独立最终审阅通过。完整A03跨库恢复、SDK合作式退出、A11真实任务质量及11项总验收继续未完成。

## 11月30日最终只读复核与维护交接

独立子任务 `round81_final_review` 已完成源码与证据复核，未发现本轮阻断问题：32个验收文件SHA匹配，131/341/29节点与上述结果一致；5个新增或变动函数及25个保持函数符合限定范围；真实SQL锁等待、验证后绑定变化、历史epoch和合法claimed补齐合同均有覆盖。其未重新执行测试、编辑文件或操作生产。主任务另核归档40文件SHA全部匹配，保留原封存内容。

随后读取另一会话的最新状态，其仍为active/waitingOnApproval；该会话报告旅行候选未通过公网门禁，已经回退至830文件旧release、本机旧应用就绪，正在排查受管隧道连接失败。本轮未独立验证该服务状态，也未参与其恢复或回退。维护所有权仍在该会话，因此第81轮继续保持未部署，不以其回退完成当作可开始并行维护的许可。后续必须等待该会话实际结束维护，再重新核基线、运行身份与发布预算；当前prepare仅作历史证据。


## 12月5日维护完成后的重新核对

另一会话现已结束，保存的实施记录证明高德接口绑定修复已上线，本机/官网公开地标转换通过。随后只读读取实际release指针及监督器状态：release仍为 `20261120-222250-7dff60`，生产发布清单已从本轮原830项基线增加至832项；`commands.py` 仍是旧SHA `866f8d18f742b5e253a789bb3bf5eae6551e9cb63b4dd3da2705f0757fe54e74`。实际运行run已更换为 `994bfb7e1342493693f4cfd3c616eb4c`，应用PID/创建时间与旧prepare不一致，监督器与隧道身份也不同。当前应用重载计数2，控制器上限3，只剩1次加载；发布合同要求预留一次回退，并在apply前拒绝 `server` 计数大于1。因此当前不能沿用旧prepare或安全执行第81轮加载。

本轮只读状态文件与之前成功的维护回执；没有发健康/地图请求、写生产文件、备份数据库或重启服务。下一步需在当前身份/实际release下重新生成限定候选和测试证据；但受管加载安全门仍有意拒绝本次部署，因为无法同时预留发布与回退。不得放宽加载计数门禁或把单次剩余加载用于发布而失去回退能力。候选保持本地已验证、尚未部署。地图修复成功不等于命令终态修复已上线。
