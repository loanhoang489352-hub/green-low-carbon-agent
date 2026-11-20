# 第75轮：流式自然结束稳定终态已限定上线

日期：2026-11-19，Asia/Shanghai。状态：**已设计、已实现、已验证、已部署**。本轮属于 A03/A11 的一个边界修复，完整11项仍未全部验收，automation 保持。

依据：[先行设计](../design/agent-stream-sticky-eof-loop75-2026-11-19.md)、[证据与失败原文](evidence/architecture-loop75/README.md)、[结构化结果](evidence/architecture-loop75/summary.json)。本轮运行时收到新的心跳，继续同一轮，没有另起执行器。共享工作线程检查为 idle；协作代理只读审阅，不执行生产控制。

## 问题与实现

BoundedSDKStream 首次读到 EOF 后没有保存耗尽状态，后续 next 向已退出的 worker 排队，可能在额外 closed 消息后触发 LLM_WAIT_TIMEOUT。该正常结束因此可能误变成失败。单文件 `src/agent/llm_stream.py` 新增独立 `_exhausted`：消费者观察正常终态后保持 StopIteration；在消费锁前及取锁后都检查终态，覆盖另一个消费者在取锁前被调度暂停的窗口。

EOF 不设置 closed，不跳过 SDK.close 或工作线程清理；清理尚未退出时容量仍占用，显式 close 仍按原期限等待及传播控制异常。未耗尽的跨Run/并发消费守卫、软清理异常、原每次pull等待、同步/异步准入及业务接口保持。没有 schema、模型、Jev、检索或排序改动。

## 可复核验证与失败留痕

使用 `.dev-run/architecture-loop75/build.py` 从实际release的804项manifest构建候选，只覆盖目标源；没有从dirty工作区整包发布。以下命令均使用 `.venv\Scripts\python.exe -B -X utf8`：

- `run.py before`：最终16条新增合同在旧源码上 **13失败、3通过**。其中两条固定真实线程的锁前调度窗口也复现失败。
- `run.py final3`：**373通过、0失败、0跳过、1条旧utcnow警告**，含16新+357旧。旧11个模块SHA与第74最终证据相同；总12模块覆盖流式、同步、异步、取消、期限、持久取消、控制异常、工具准入、传输及逻辑预算。
- `-m pytest .dev-run/architecture-loop75/test_reload.py -q -p no:cacheprovider --basetemp=.dev-run/architecture-loop75/publisher-pytest --junitxml=.dev-run/architecture-loop75/publisher.xml`：**8通过**。含成功、安装失败、重载失败回退、外来run/未知SHA拒绝、控制器消费时身份漂移、完整测试证据和缩减测试集拒绝。
- 最终隔离审计：1741次SQLite连接均在合成目录；外部数据库尝试0、网络尝试0；53个Windows标准库asyncio唤醒socketpair单列，不是外部请求。没有模型/地图新调用。

失败过程完整保留，未抹掉或计为通过：

1. 候选构建仍在运行时过早启动测试，WinError267，测试未执行；等待构建完成后重新启动，留 `setup-failure.json`。
2. 首14条旧源8失败；复核发现3例外层raises可能吞掉错误位置，补明确检查点断言，旧源变为11失败3通过。
3. 首候选371项368通过3失败，原因是本轮新增夹具误把独立stream与sync计数都期待为1。实际合同stream=1、sync=0；先写设计，再修夹具，保留实际容量拒绝与真实退出检查，旧测试未改。
4. 修夹具后371全过；独立只读审阅又指出锁前调度窗口，补两条真反例和锁内复查，再完成最终16条旧源与373条候选验收。未用中间371通过替代最终范围。

协作代理的具体建议见 [review-notes](evidence/architecture-loop75/review-notes.md)。它确认EOF合同并发现计数断言及并发窗口；后续额度错误，未声称最终候选/发布脚本已获独立签字。最终验证和发布由主代理完成。

## 发布、SHA与备份

实际release：`.public-run/releases/20261115-005155-d2e329`。发布目标仅 `src/agent/llm_stream.py` 及manifest对应项。

|证据|值|
|---|---|
|旧源SHA256|`bb9b10a7d2efdaa8da4483f5acaaa1db54fe27b4bc6f5da07c4dd7fbadb886f8`|
|最终源SHA256|`9df6aa27acc2cd0d977979d00385b543da73c029404dd647d07934b3e77399ac`|
|最终manifest SHA256|`538fd823c1b66b8211b993ddcafc4e53f71862151d48283a8732e5a8f719408f`|
|373测试节点集合SHA256|`55bd95de406c5b8b3914c123e85f1ea0260b2ddae48a45edb1e18be6826ae26c`|
|受管run|`8e553194899e46e18aa881a24638bb95`|
|发布完成|2026-11-19 15:55:05 +08:00|
|应用PID|29780 → 16800；server重载计数1 → 2|
|本次维护保持|监督器44828、准备时隧道23920、tunnel计数1|

本轮开始读到的隧道还是10500/计数0；**在发布准备之前**状态已变为23920/计数1。prepare记录绑定的是新的实时身份，apply及最终核对保持它。本轮没有调用隧道重连或修改网络，不把前后两个观察时点混成“全轮隧道从未变化”，也不推断变化原因。

使用既有受管 `restart_app`，**应用加载1次、回退0次**；发布前保留一次回退额度。17个SQLite库备份到 `data-prod/.maintenance-backups/architecture-loop75-20261119`，逐库quick_check通过；原源与manifest备份、SHA及回退演练已完成。此备份不是跨库原子快照，stream_runs闲置检查也不是原子停写。备份未进入普通文档或外发。

804项manifest全核对，803非目标SHA保持；`.env.prod`、network.json、cloudflared-config.yml、release.json及public_server.py五项保护SHA保持。域名greenagent.top、data-prod、8001、同名隧道和网络配置保持。

发布前15:54与发布后15:55的本机/官网ready、health共8项均HTTP200且语义通过。使用有界curl，只读健康接口；没有实发模型/地图请求。前轮记录的公网间歇超时原因仍未诊断，不能把本次8项通过称为长期网络稳定性证明。

证据目录62项文件的SHA索引已全核对：[artifacts-sha256.json](evidence/architecture-loop75/artifacts-sha256.json)。脚本原文只作审计，下轮不能直接重放旧发布，要重新核对release、身份、余额和测试SHA。

## 尚未完成与接续

已开始SDK仍是合作式停止；完整Run跨库完成协调、重启恢复与其余11项独立任务质量门禁继续。此合同测试不代表真实provider质量或自然人节能收益，不重用旧4次真实模型额度，不改变Jev/检索先审边界。当前server计数2/3，下一次需要加载应用的发布不能直接复用本轮“发布+回退各一次”前置；须按实时受管状态、已授权维护范围重新准备具体候选和回退，不修改计数绕过上限。
