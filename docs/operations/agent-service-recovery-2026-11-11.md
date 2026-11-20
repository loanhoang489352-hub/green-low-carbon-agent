# Agent 受管服务已恢复，保留本机托管限制

记录日期：2026-11-11（Asia/Shanghai）。承接用户对恢复所需权限/工具的明确授权与“继续”，按[恢复设计及启动前修订](../design/agent-service-recovery-2026-11-10.md)执行。当前验收是既有服务恢复访问；没有发布新的产品源码，动态地图、记忆优化和11项架构整体验收仍未完成。

## 结论与证据

2026-11-10 22:23:06执行一次现有受管start，恢复固定release `20261013-002655-93aa2b`。新run为`06b77641866643d68fbc7936fdcd528f`；由管理器产生新状态，没有从旧PID/预算伪造状态。2026-11-11 08:58:29最终只读核验：

- supervisor/server/tunnel三身份全部相符；PID分别25084/40336/37032，8001和20249监听均属于对应进程或其子进程。
- 本机首页、`/api/health`、`/api/ready`、`/api/agent/capabilities`全部HTTP200；health `ok=true`、内部status `ok`；ready为true；隧道edge_ready为true。
- 独立协作者使用正常TLS，每个地址仅请求一次：08:58:26官网首页HTTP200；08:58:28公网ready HTTP200且`ready=true`。
- 应用重启计数0；隧道4次由既有watchdog自动重连。人工start共1次，stop/restart-app/prepare/代码发布均0次。
- 最终674个冻结生产保护文件及668个release manifest目标全部SHA一致，包括控制器、release入口、现有配置。greenagent.top、data-prod、8001、同名隧道和网络配置保持。

证据见[evidence/service-recovery-20261111](evidence/service-recovery-20261111/result.json)。独立公网结果是协作者实测返回的结构化转录，不伪称原始HTTP抓包。未调用chat、模型、地图，不消耗此前已用完的真实模型额度；未外发用户原始资料。

## 恢复依据与前次判断纠正

1. 域名未到期：先前已核实RDAP active、到期2027-10-11；故障时公网530/1033与无健康隧道一致。
2. D2之后main.py的差异来自第47轮已部署启动守卫，实际SHA为`e8d21c21acf6799aa32b40fc0a48f9b2c2aab14fc07090fcca1849028458d2eb`。控制器SHA为`3408bd1902dc2eb31a5e45f443c2ca6204fd0ce559868df8ea837b8940544a07`。没有倒退到D2入口或把dirty工作整包上线。
3. 十个Python进程的命令行/路径在当前执行身份下不可读；Win32查询返回ACCESS_DENIED(5)，不能把空字段当作不存在。正常Windows管理员提升返回“操作已被用户取消”，没有重复弹窗、修改ACL或停止这些进程。
4. 随后普通只读OS开机时间给出新的独立证据：2026-11-07 01:01:00.791235+08开机，旧STATE/public-url最后写入均为01:00:49、早于开机，原字节数天未变。旧进程不能跨该重启存活；现有控制器启动即写STATE，最长120秒启动等待后仍持续更新，且8001/20249无监听、cloudflared不存在。启动前先补设计，以这些重启/生命周期证据代替“所有其他Python命令行必须可见”的过度前提，不绕过进程保护或UAC。
5. 实际legacy协议只读探测返回`no_recorded_protocol_data`，不读用户字段、不造空库通过守卫。应用保持第47轮启动保护。

## 备份、操作和测试

本次操作工具位于`.dev-run/service-recovery-20261110/`，独占创建`start-attempt.json`防止重复启动，调用前重新核验SHA、端口、原备份及不超过120秒的宿主机证据。PREPARED固定有效，未触发prepare。其文件不是新产品部署。

原state与public-url备份在同目录`*.before.bin`，只留运维目录，不进入研究证据正文。state为1336字节，SHA `e6c5b2ff5b38460f60b8a4a405dfe736eaf4a028d468623ce4e9ca004a5c5f11`；public-url为25字节，SHA `61126de1b795b976f3ac878f48e88fa77a87d7308ba57c7642b9e1068403a496`。源/备份一致后才启动；未用损坏备份覆盖新有效状态。

实际命令：

```powershell
.venv/Scripts/python.exe -X utf8 -m pytest tests/test_public_server_control.py tests/test_public_state_write.py tests/test_public_named_tunnel_command.py tests/test_public_tunnel_watchdog.py -q --basetemp=.dev-run/service-recovery-20261110/pytest-tmp --junitxml=.dev-run/service-recovery-20261110/control-tests.xml
.venv/Scripts/python.exe -X utf8 .dev-run/service-recovery-20261110/recovery_check.py preflight
.venv/Scripts/python.exe -X utf8 .dev-run/service-recovery-20261110/recovery_check.py backup
.venv/Scripts/python.exe -X utf8 .dev-run/service-recovery-20261110/recovery_check.py start
.venv/Scripts/python.exe -X utf8 .dev-run/service-recovery-20261110/recovery_check.py verify
```

四个既有管理器测试模块37项通过，0失败/跳过，5.03秒；均为合成合同，不是聊天/地图效果。恢复前后检查与当前公网结果如上；没有因只修运行状态而重复整库测试。

## 中间失败、睡眠与局限

首次恢复后公网四端点均HTTP200。后续证据脚本误把64KB JSON上限用于较大首页，curl63提前退出；改正仅测试脚本后一次Python子进程包装器90秒超时。后续原生curl又分别出现连接超时28、TLS握手35；均如实留存，不能伪称当时持续可用。

主机System事件42在2026-11-10 22:26:38、107在22:26:45，Power-Troubleshooter事件1在22:33:07，表明期间发生睡眠/恢复。隧道日志22:26:40起有网络不可达、之后有QUIC超时，22:37重新注册连接。现有watchdog自动重连，没有再次手动start，也未改协议auto/代理/DNS/防火墙。sleep和网络故障时间相符；未进一步取得睡眠原因码，不能断言是自动空闲、合盖或用户主动睡眠。次晨独立公网200和本机三身份验证才作为最终恢复证据。

2026-11-10末次只读睡眠原因/公网复测申请曾因自动审批服务使用额度耗尽而未执行；这是审批系统不可用，不是判定动作不安全。未绕过；2026-11-11用户继续后重新正常申请并执行当前只读验收，已不构成本轮阻点。

此次恢复不保证电脑睡眠/关机/断网时官网仍可用。没有擅改系统电源策略、注册开机自启或迁云；主机持续托管/开机恢复属于后续可靠性工作。Microsoft官方[SetThreadExecutionState说明](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-setthreadexecutionstate)已查阅：进程可声明工作状态以避免空闲睡眠，但不能阻止用户主动睡眠。该方案只是研究备选，未实现/安装。

## 状态与下一步

已设计：一次恢复及证据修订；已实施：原受管实例恢复；已验证：37合同、本机四端点与三身份/端口、独立公网首页/ready；新产品部署：无。若本run需要撤销，只允许在三身份/归属复核后使用受管stop，不恢复旧损坏状态。当前恢复成功，无需回退。

11项架构及地图/记忆相关工作按原台账继续；本次不关闭automation、不宣称完整任务验收或自然人效果。后续限定发布可使用新的真实运行状态核对，不再沿用“STATE全NUL/服务未恢复”的旧阻点，也不能把旧D1/D2审批或旧预算套在新run上。
