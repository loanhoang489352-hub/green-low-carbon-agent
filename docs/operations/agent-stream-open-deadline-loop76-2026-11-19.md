# 第76轮：流式创建准入截止点已限定上线

日期：2026-11-19，Asia/Shanghai。**已设计、已实现、已验证、已部署**。对应A03/A11有限合同修复；完整11项仍未全部验收，automation继续。

依据：[先行设计](../design/agent-stream-open-deadline-loop76-2026-11-19.md)、[证据说明](evidence/architecture-loop76/README.md)、[结构化结果](evidence/architecture-loop76/summary.json)。开始读取四份接续文件，确认无重叠执行，共享仓库另一线程为idle。

## 问题与改动

原流式创建在worker启动时使用原timeout，opened等待则在submit返回后才重新计时。Run整体尚有预算、调用者尚未标记超时的情况下，排队到原open期限之后仍会创建SDK流。

唯一产品改动 `src/agent/llm_stream.py`：submit之前锚定open截止点；worker在创建前检查Run/abandoned，再计算剩余时间，非正值以既有LLM_WAIT_TIMEOUT停止且不进入传输；合法排队从SDK原生timeout扣除；opened等待共享原截止点。准入检查放在_run的try内部，仍通过原error消息/清理路径通知调用者。

后续pull与close各自时限保持，不以open截止点限制整段流；第75轮sticky EOF与锁内复查、真实退出容量回收、控制异常身份、无Run直接调用均保留。不改模型、Jev、检索、排序、schema或前端，不退款逻辑请求次数。

## 实验设置与结果

从实际release的804项manifest冻结候选，只替换目标；合成SDK、真实线程/Event调度，目标及等待模块使用独立虚拟monotonic，Run时钟独立。所有测试使用隔离数据目录、空凭据环境，阻断外网与生产SQLite。

命令均通过 `.venv\Scripts\python.exe -B -X utf8`：

|命令/阶段|实际结果|
|---|---|
|`.dev-run/architecture-loop76/build.py`|804清单核验并构建actual-release候选|
|`run.py before`|13新增：7失败、6通过，旧源真实反例|
|`run.py final`|386项：384通过、2个旧虚拟时钟夹具失败|
|`run.py final2`|386通过、0失败、0跳过，1条原utcnow警告|
|`-m pytest .dev-run/architecture-loop76/test_maintenance.py .dev-run/architecture-loop76/test_evidence_gate.py .dev-run/architecture-loop76/test_stop_snapshot.py -q -p no:cacheprovider --basetemp=.dev-run/architecture-loop76/publisher-pytest --junitxml=.dev-run/architecture-loop76/publisher.xml`|13维护/证据门禁演练通过|

首候选失败原因：loop73逐pull与loop15正常流测试将虚拟Run时间和新增真实open时钟混用，原精确timeout==1得到0.999xxx。先记录设计再给两测试绑定已有虚拟时钟；**67+47条原assert AST全部保持**，其余10个旧模块SHA与第75最终证据一致。首失败日志/XML、旧夹具及修改patch全部保留，未降低断言或移除用例。

13新增涵盖：等于/超过open期限的worker不能创建；排队0.25秒从1秒缩为0.75；延迟进入opened不能重启计时；open截止后后续pull继续合法；取消/Run期限/日志不可用优先；原生ValueError/TimeoutError/KeyboardInterrupt身份；无Run原对象；submit失败归还容量。第75流式结束、原配置客户端、同步/异步、持久取消、工具准入与预算等合计386项共同验收。

维护演练覆盖成功、安装失败、启动前/后失败、外来run拒绝、实际停机读取点run/进程身份/计数漂移、正常快照接受、完整证据、只保留新测试/同大小节点替换/删除修前失败的拒绝。

最终隔离报告：1747次SQLite连接，越界数据库尝试0、外部网络尝试0；53个Windows标准库asyncio唤醒socketpair单列。新模型/地图/路线请求0，不复用旧4次额度。独立只读审阅确认缺口、范围和实现；最终回归与发布由主代理完成，见[review-notes](evidence/architecture-loop76/review-notes.md)。

## 受管发布与保护

实际release `.public-run/releases/20261115-005155-d2e329`，仅安装目标源及manifest对应SHA。旧应用重载2/3，仅余一次，不能同时预留发布与回退；按已有授权使用既有受管stop/start维护一次，同名隧道重连，未手改重载计数、控制器或网络配置。

|项目|结果|
|---|---|
|旧源SHA256|`9df6aa27acc2cd0d977979d00385b543da73c029404dd647d07934b3e77399ac`|
|最终源SHA256|`3ce8c1b175dea2c1bf9d3fa5e44289351760bbfd99cd5063f1f4c35ad46a4d97`|
|最终manifest SHA256|`cb6a661acf840767f603340408e96f1abe163f4c5f5441efdba0d7724cd63077`|
|386测试节点集合SHA256|`6fcd3363deb8f781f34f7a9b1353608ac53e442f58841b1fb69cbf2dd054f7a6`|
|发布完成|2026-11-19 21:32:18 +08:00|
|旧run|`8e553194899e46e18aa881a24638bb95`|
|新run|`1a4daee8a88e405884e5d62807b2aab1`|
|新进程|监督器43356、应用4800、隧道44732，server/tunnel计数0/0|
|维护/回退|受管启动1次，回退0次|

停机消费点核对完整原身份及计数；确认旧进程和8001释放后，17个SQLite库私有备份并quick_check通过，位置 `data-prod/.maintenance-backups/architecture-loop76-20261119`。原源、manifest及备份SHA已核，预备最多一次受管回退，没有触发。逐库backup不等于跨库原子快照，停机前stream闲置查询也仅是快照。

最终804清单全SHA通过、803非目标保持；`.env.prod`、`.public-run/network.json`、`.public-run/cloudflared-config.yml`、`.public-run/release.json`、`scripts/public_server.py`五项保护SHA一致。greenagent.top、data-prod、8001、同名隧道及DNS/网络配置保持；共享dirty工作未整包发布。

维护前21:28、维护后21:37本机及官网ready/health共8项均200且语义通过，记录在两个curl-probe中。前轮公网间歇超时没有在本轮诊断，不把本次通过当长期稳定性证明。55项证据及[SHA索引](evidence/architecture-loop76/artifacts-sha256.json)已核对；无原始用户对话、定位或密钥，生产备份未外发或复制到公开证据目录。

## 局限与下一步

本轮保证的是worker准入检查点及首次等待共用期限，**不是任意调度下原子阻止SDK创建**。transport内部再次checkpoint若阻塞，可能越过先前采样的期限，这与现有同步/异步路径一致；下一单元应统一设计三入口在原生调用附近的期限复核及慢journal反例。已开始SDK仍合作式停止，不谎称被强杀。

完整Run跨库完成/恢复、统一领域执行和其余任务质量门禁继续，不以386项测试替代真实provider质量、自然人效果或11项全部完成。保持Jev/检索先审流程和真实服务预算边界。
