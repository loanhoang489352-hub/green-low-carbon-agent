# 第70轮：无命令编号运行的终态取消检查

2026-11-15，关联A03、A11。[设计与维护修订](../design/agent-terminal-cancellation-loop70-2026-11-15.md)。

## 实现与范围

基于实际release `20261115-005155-d2e329`，只改 `src/agent/run_context.py`：done、partial、waiting_user均向终态事务传递提交前预算/取消检查；命令回执仍按实际有无绑定。此前无command_id的合法请求在最后checkpoint后等待写锁或提交时收到取消/超时，可能仍写正常终态。

旧源SHA `7aa94c79791dc3436a0ed6214e4099313b5578f0a333c8b9479387dd445dfbd5`，候选SHA `fb34a2da37ef37f41217170db4b3490f0875cfde2d743a6160b1c08d88cfac9c`。候选从实际发布清单复制，774个非目标清单文件单独冻结，未整包使用dirty开发树。没有schema、模型、排序、地图或网络配置改动。

## 验证与失败过程

隔离运行器固定候选导入路径/运行前后SHA，合成数据目录、空env与mock，阻断Python进程外网及越界SQLite。各阶段`network_attempts=0`、`outside_database_attempts=0`；这属于该审计进程的边界证据，不声称操作系统对所有子进程全面审计。

- `run.py before`：实际旧源12项中9失败、3通过。三正常状态×取消/超时/无停止9项，加真实SQLite写锁竞争1项、增强聊天真实入口无命令的取消/超时2项。
- 首次相关回归因候选缺`agent_stage_cases_v1.json`收集失败；补入原合成评测夹具后，`run.py final2`为174通过、8失败。8失败均为原生前端测试缺原CJS夹具，保留日志与XML。
- 补入原`waiting_user_recovery_loop49.cjs`后，`run.py ui`同8个失败节点全部通过、19未选择。按classname+name去重合并为182项通过、0未解决失败/跳过，含12新项与命令原子终态、STM回执、冷恢复、Run、中断及等待恢复回归。两条既有utcnow弃用警告保留。这里的182是合并验证结果，不描述为首次单次全绿。
- `python -m pytest .dev-run/architecture-loop70/test_atomic_files.py -q -p no:cacheprovider --basetemp=.dev-run/architecture-loop70/atomic-test-temp --junitxml=.dev-run/architecture-loop70/atomic-tests.xml`：2通过。验证正常替换/回退及replace失败原文件保持、遗留临时文件不阻断回退。

完整运行命令为项目`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop70/run.py <phase>`。12新项仅证明此提交窗口语义，不证明外部SDK硬停止或自然人效果；已提交STM正文继续保留，最终检查之后才到达的信号仍受合作式取消边界限制。

## 首次发布失败及实际恢复

首次按原受管restart_app执行。原监督器41388/隧道39224、run b29b4a578e4742739bda8021b7673995、应用41756、计数1/0。首个新应用34660预热超过监督器120秒上限，自动下一次启动16124；发布包装器150秒超时，恢复旧源及原manifest。计数达到3/0，没有重写计数或再调用restart_app。首次四个health/ready探测失败保留。

随后16124与原监督器/隧道在06:49正常ready，但进程早于文件回退启动，不能把文件恢复说成运行版本已回退。独立审查另发现原包装器固定临时名可能阻碍replace失败后的回退，实际未触发；新维护使用独立UUID临时名，并通过上面两项离线故障演练。原脚本和失败记录留存，不将此潜在工具问题混为冷启动失败原因。

## 发布状态

首次发布回退后，另一会话完成设置、地图与公交碳排更新，实际运行编号变为 `69c273cda08d4a938efd4ddd1b123bd4`，应用19328，应用与隧道重启计数均为0。第70轮此前准备的整次维护没有执行。继续使用刚刚完成维护的运行实例，以其当前清单重建候选和备份。

新基线相对首轮基线有5个非目标变动，分别是 `extended.py`、`carbon.py`、`beta-features.js`、`index.html` 和 `travel-map.js`。冻结775项后只替换无命令编号运行的提交检查。`python -X utf8 .dev-run/architecture-loop70-rebased/run.py release` 在这份候选一次通过182项，0失败/错误/跳过，耗时47.84秒，2条既有弃用警告。隔离审计记录10,236次SQLite连接、0次越界、0次网络尝试。`publish.py prepare` 复核报告/文件后备份当前源文件与manifest。

发布前，本机及官网 `/api/ready`、`/api/health` 均返回200。首个探针误读顶层status判两项失败，按实际路由改读`health.status`并同时检查`ok`后复核，两处均为ready=true、health.status=ok。首次错误判读保留在时间戳记录中。

第70轮补丁已设计、已实现、已完成当前基线隔离验证。受管发布与线上核验结果见下文。

**已限定部署并完成线上核验。** 待另一维护会话完成后，以新基线执行一次受管应用重载。原运行编号 `69c273cda08d4a938efd4ddd1b123bd4`、监督器22832和命名隧道27168核对一致，新应用33808替换19328。新周期计数从应用0/隧道0变为1/0。发布清单只有 `src/agent/run_context.py` 的SHA改变，774项非目标和5个受保护文件逐个复核通过。11月15日11:44（北京时间）本机及官网四项均HTTP 200，ready=true、health.status=ok。生产验收范围为加载、指纹和服务可达性，取消与超时的行为证据来自隔离SQLite及增强聊天入口。[线上证据](evidence/architecture-loop70-release/release-result.json)、[离线验收与复现](evidence/architecture-loop70/offline/README.md)。

发布命令使用 `.dev-run/architecture-loop70-rebased/publish.py apply`，保留了新基线目标及清单的回退副本。本轮未改受管控制器，不调用真实模型或地图。单文件修复已交付，下一轮优先核对真实外部调用边界上的取消确认与资源回收，以及这些状态在任务验收门禁中的表现。

## 未完成边界

A03完整质量范围、外部SDK中断、全领域恢复与任务验收仍按台账接续；A07/A08检索/Jev先审和新真实模型预算、自然人实测依赖保留。本轮未新增真实模型或地图请求，没有读取/外发生产用户对话。
