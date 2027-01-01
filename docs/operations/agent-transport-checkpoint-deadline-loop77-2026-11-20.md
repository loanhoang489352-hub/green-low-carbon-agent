# 第77轮模型传输检查耗时修复与恢复记录

设计开始2026-11-20，恢复与发布2026-11-21，Asia/Shanghai。关联 A03/A11。[设计](../design/agent-transport-checkpoint-deadline-loop77-2026-11-20.md)。状态：已设计、已实现、已验证、已限定部署；本机/官网前后8项通过，84项证据SHA归档。11项整体未完成。

## 原因与实现

第73/74/76轮已将同步、异步及流式创建的排队耗时纳入绝对期限，但 llm_transport_attempt 内仍再执行 provider_timeout/Run checkpoint。其持久化检查耗时可能跨过此前采样的remaining，旧源仍进入SDK。四源仅增加原deadline与同一clock传递，并在内部checkpoint后、transport计数前扣耗时；超时沿现有预算停止，逻辑调用不退款。HTTP、无Run路径、流式后续pull/close与sticky EOF保持。没有改模型、检索、Jev、排序或画像参数。

## 候选与测试

实际基线为 `20261120-222250-7dff60`，830 manifest文件，四源开始时与工作区一致。复制实际release资产到 `.dev-run/architecture-loop77/candidate`，不整包复制dirty工作。空ENV、独立DATA/TEMP、LLM_MOCK及离线嵌入；审计拒绝外部网络和隔离目录外SQLite，关闭测试调度器。

|阶段|总数|通过|失败|解释|
|---|---:|---:|---:|---|
|before|32|14|18|初始旧源反例；包含两条跨线程journal优先级错误假设|
|final|418|416|2|旧386全过；与旧源相同的两条新夹具假设失败|
|before2|33|16|17|澄清同边界异常身份，增加direct例|
|final2|419|419|0|首次澄清后全部通过|
|before3|36|19|17|最终新测试旧源反例：12行为缺陷、5新内部接口合同|
|final3|422|422|0|36新＋386旧，0跳过，1个旧utcnow警告|
|publisher|21|21|0|四文件部分安装失败/manifest失败/重载失败回退，未知SHA/run拒覆盖，两次控制器读取点身份/计数变化拒绝，证据节点门禁|
|recovery-tests|6|6|0|旧状态变化、旧三进程任一存活、端口占用拒绝恢复；合法静止状态可恢复|

最终13个旧模块SHA与第76轮完全相同。422节点集合SHA：`b0013693519b49e38bf145514795c7f9bdf392925b2bce6e9158ebf1aee4508d`。1746次SQLite连接均隔离，越界数据库0、外部联网尝试0；63个Windows asyncio本地唤醒socketpair单列。新增模型/地图**测试请求0**，不能将正常生产后台任务计为本次离线验收请求。

测试命令：`.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop77/run.py before|before2|before3|final|final2|final3`（各阶段分别执行，不是同一条shell管道）；工具演练：`python -B -X utf8 -m pytest .dev-run/architecture-loop77/test_reload.py .dev-run/architecture-loop77/test_evidence_gate.py -q -p no:cacheprovider`；恢复演练同命令替换为 `test_recover.py`。对应XML/边界JSON/日志保留，失败未覆盖。

独立只读审查 next_contract_audit 核实四源和异常边界；特别指出不同线程的journal错误与等待超时可能由调用方先观察后者，不能承诺全局错误优先。最终保留三入口竞争安全例，要求SDK/transport为0及容量归还；direct例要求同一异常实例。原始失败及修订原因均保存。

## 发布前旧服务失败及受管恢复

11月20日22:58已冻结发布记录，22:59本机/官网4项200；宿主切换后等待回执失效，尚未执行发布。11月21日接续发现原run `2b3fd5e648b646d0a9ab5a6a071355db` 在01:44失败停止，server计数4。原四源和清单仍未改变，不能把该故障归因于未发布候选。

只读status确认旧监督器不存活；日志没有保存明确子进程退出码。早期ready连接中止异常不证明进程失败根因。一次Windows事件提取脚本因无名称字段出现解析错误，未取得有效根因证据，该诊断尝试不作为验收依据。未杀未知PID、未修改网络或额度文件。

按新增设计说明及既有恢复授权，原源全SHA/五保护不变、原三身份均不存在且8001空闲后，由原控制器启动**一次原版本**。08:51:52核验恢复：新run `d6bd7f276d5f4d22904289e4a5a169c3`，监督器12896、app30468、隧道30556，server0/tunnel0。同名隧道及配置不变。恢复完成不代表退出根因解决。

## 限定发布

保留原 `publication`，在 `publication-rebased` 重冻新身份；08:52:25–26新本机/官网ready/health四项200。执行 `.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop77/rebased.py apply`，走正常自动审批和原public_server受管机制。

- 17库私有备份到 `data-prod/.maintenance-backups/architecture-loop77-20261120`，逐库quick_check通过；非跨库原子快照，备份内容不入公开证据。
- 2026-11-21 **08:52:51**四源＋manifest加载成功：run/监督器/隧道保持，app变8216，server1/tunnel0，发布重载1、回退0。
- 所有非目标826文件、`.env.prod`、network.json、cloudflared-config.yml、release.json、public_server.py五保护SHA核对；完整830清单校验由最终归档再次确认。

|源文件|最终SHA256|
|---|---|
|src/agent/provider_runtime.py|425df213b74d5a0f1e3bba83d20c067aa6f06519100b1668cee91841840d4270|
|src/agent/llm_wait.py|e07e39edfbe6db8e51d7414b389b24d71cd7e0fdc1a11a56e0e585fb0d52de1e|
|src/agent/llm_async.py|b99760ab25d118f03fe88475401a5df32e935c4788f98b68835b712bcea3cf19|
|src/agent/llm_stream.py|aab14a673c72a6791a06be843b74bec09b713ab9d9b7ed847315b2fde1bfe979|

## 限制与下一步

当前只补齐 transport checkpoint 耗时扣减；预算锁等待和最后检查至SDK调用之间任意线程暂停不是原子保障，已启动SDK仍为合作式停止。正常/边界/异常合成合同通过不能代替真实服务质量或自然人收益。旧服务反复退出根因仍待独立调查（先补只读进程退出证据）；跨库完成/恢复及其余11项质量门禁继续，automation不关闭。

## 最终核验与交接

08:54:08–09本机和官网ready/health四项HTTP200且语义正确，连同恢复后发布前四项共8项通过；前一日四项单列，不冒当前稳定性。`finalize.py` 校验830 manifest全SHA、826非目标、5保护、新运行身份、四部署源及386旧测试，归档[84项证据](evidence/architecture-loop77/README.md)和[汇总](evidence/architecture-loop77/summary.json)，`artifacts-sha256.json`全部复核。

最终manifest SHA256：`4319a6cbb07674b3f6f3c352645058bbb116685d0a703fe72da96e6be7401d12`。正常启动恢复1次，限定四源app加载1次，回退0；域名/端口/数据/命名隧道与网络配置保持。没有重用旧4次模型额度，也没有新真实模型/地图验收。
