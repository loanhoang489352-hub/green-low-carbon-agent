# 第77轮：模型传输内部检查耗时与操作截止点

日期：2026-11-20，Asia/Shanghai。2026-11-21接续完成：已设计、实现、隔离验证及限定部署。承接第73/74/76轮及其独立审查遗留，关联 A03/A11。[实施与证据](../operations/agent-transport-checkpoint-deadline-loop77-2026-11-20.md)。

## 问题与依据

同步、异步和流式 open 已在提交前确定绝对期限，扣除排队时间；但调用 llm_transport_attempt(remaining) 后，provider_timeout 再执行 Run checkpoint（可能读取持久化取消日志）。该检查耗时尚未从 remaining 扣除，可能使已过操作期限的 SDK 被发起。问题可在隔离时钟和合成提供器中复现，不需要真实模型服务。

本轮实查生产已变为 `.public-run/releases/20261120-222250-7dff60`，run `2b3fd5e648b646d0a9ab5a6a071355db`，app39332、监督器32964、隧道46844，server0/tunnel1。四目标源与该 release 相同；必须重新冻结全部 manifest，不能沿用第76轮旧发布清单。同目录另一个活动对话在做设计/代码复盘，未观察到发布执行，本轮仅修改以下四源。

## 范围与实现

1. `src/agent/provider_runtime.py` 的 llm_transport_attempt 增加可选 keyword-only deadline 与 clock；deadline 存在时必须显式提供生成该期限的时钟。在现有 provider_timeout/checkpoint 完成后、transport 计数之前重算 min(timeout, deadline-clock())。<=0 调用现有 budget.stop_llm_wait('LLM_WAIT_TIMEOUT')；取消和 Run 总期限仍由现有预算检查优先处理。
2. `llm_wait.py`、`llm_async.py`、`llm_stream.py` 三个 Run 入口传原 deadline 与本模块 time.monotonic，不延后重建期限，不混用真实钟和虚拟钟。
3. 无 deadline 的原 helper 调用、无 Run 的原路径、HTTP provider_attempt 保持。流式后续 pull/close 独立时限与 sticky EOF 不改。逻辑模型计数不退款，传输计数只在准入成功后增加，实际退出后回收容量。
4. deadline 仅为内部调用合同，新增 deadline 无 Run 或无 clock 的误用应显式拒绝。deadline 非有限值显式 ValueError。生产三个入口均满足该合同。

本次不保证预算锁等待和最后检查至 native 调用间任意线程暂停的原子性，也不能强制终止已启动 SDK；后续验收继续如实标注。无模型/地图请求，检索/Jev/参数与排序无改动。

## 验证计划

新合成测试按同步/异步/流式三入口覆盖：正常无耗时、部分耗时扣减、等号/超出期限拒绝、取消/Run总期限/journal异常优先、SDK原生异常身份、容量归还；直接 helper、无 Run、HTTP兼容及非法内部参数。注入真实 checkpoint 调用位置，保留真实线程池/asyncio，时钟为有界可控值。先在冻结旧源运行同一新测试取得红例，再四源替换，运行第76轮386项相关合同加新测试，测试代码不因修复结果降低断言。

候选从当前 release 的 manifest 复制资产，合成 DATA/TEMP 和空 ENV，拒绝外部网络与越界 SQLite。冻结源、节点集合、测试哈希、隔离审计和失败记录。对多目标发布工具增加部分写入失败回退及并发身份变化演练。

## 发布与回退

在已有修复上线授权内，限定四源加 manifest，所有非目标和五个保护配置 SHA 保持。发布前重新核验当前 release/运行身份、无活动 stream 的只读快照、完整回归、候选 SHA、本机及官网 ready/health；私有 SQLite 逐库备份并 quick_check（不是跨库原子快照）。使用现有 public_server.py 的受管应用重载，最多发布一次和预留回退一次，不重置监督器/隧道额度。不满足余额则先停在证据完备状态，按当前授权和维护方案判断下一步。

四源及清单原件分别备份，写入均使用 fsync/atomic replace；失败只允许恢复已知旧/候选 SHA，不覆盖未知并发改动；已尝试重载时最多一次受管回退加载。保留 greenagent.top、data-prod、8001、同名隧道和网络配置。发布后核对所有 SHA、运行身份、健康端点，再归档 operations、PROJECT_MEMORY 与逐项台账；不能把这一切片当11项全部完成。

## 首轮验证后的合同澄清（实施前补充测试修改）

旧源32项18失败14通过；首候选418项416通过，2个新夹具在旧/新源均失败：一次性 journal 异常与等待超时同时发生时，同步/流式调用方可先报告自身等待超时，不能要求不同线程上的 journal 异常一定先到调用者。本轮不改变这种既有并发裁决。将入口 journal 异常验证设为仍在期限内（耗时0.25秒），另加直接 transport 边界的已过期 journal 异常身份测试，明确“同边界不得改写已观察错误”；取消/Run总期限优先仍用1.25秒验证。首红例及首回归原件保留，386个旧测试不改；修改后以相同测试重新跑旧源和候选。

独立复核补强：保留三入口 expired+journal 竞态安全用例，允许调用方先观察到等待超时或 journal 不可用，但必须 SDK/transport 为0且容量归还；direct 例断言同一异常实例。该补强不改变产品实现。

## 11月21日接续：发布前服务已自行失败

11月20日14:59 UTC 四项健康200已落证据，但工具宿主切换使回执等待失效，未开始发布（无attempt/result，仍旧源）。11月21日接续发现原run于17:44 UTC失败停止，server计数4；只读管理器status确认监督器已死。应用日志没有直接记录进程退出码，唯一早期ready连接异常不能据此断言崩溃原因。原prepare身份失效，不调用原apply。

先按既有恢复授权对**原release旧代码**进行一次受管恢复：冻结failed STATE及SHA，验证四旧源/826非目标/五保护配置、旧监督器/应用/隧道均不匹配存活进程且8001空闲；完整核对后由原controller.start启动一次并有界等待ready。出现foreign实例/占端口立即拒绝，不杀未知进程、不更改网络或额度文件。此恢复不声称根因已修复；记录自然失败及恢复为独立过程。恢复成功且新本机/官网健康通过后，保留旧prepare文件，将新record置于独立 publication-rebased 目录，沿已验证四源app reload程序上线，候选与全部测试哈希仍须逐项一致。若恢复不成功，按实记录原因及未部署状态，不重复盲启。
