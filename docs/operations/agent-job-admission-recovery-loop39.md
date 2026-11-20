# 第39轮实施：排队任务接收回执

日期：2026-11-04，Asia/Shanghai。依据：[先行设计](../design/agent-job-admission-recovery-loop39.md)。范围 A03；设计、实现与局部验证完成，未独立审阅、未部署、未生产迁移。结果见[可核对记录](evidence/architecture-loop39/cycle39-result.json)。

## 改动与边界

新增 `server/job_receipts.py`，在现有 dialogue_state SQLite 中幂等建立独立接收表。只存随机 job_id、认证 owner、owner_epoch、固定阶段及时间；不存请求、定位、事件或答案。接收成功才提交原内存队列，真实 worker 获槽后先写 running；终结写失败不能发布成功。默认 singleton 懒加载，显式构造的旧不持久化 store 及导入无副作用，原容量/账户/等待取消与实际退出回收保持。

`chat_jobs.py` 缺 RAM 的 poll 按认证 owner 只读查既有表；缺库/旧库/跨用户与不存在保持404。真实进程 lease 证明退出才返回现有 failed 分支的 JOB_INTERRUPTED，要求新明确回合且不重放；held/unknown 不能冒称退出。已 done 但答案仅在已丢 RAM 中时返回 JOB_RESULT_UNAVAILABLE，不谎称交付。保留原 after 游标、空事件，避免页面先被游标倒退拒绝，固定消息不含异常/路径/owner资料。cancel 缺 RAM 仍404，不冒充发出取消信号。

实现自查发现同名业务 DEPENDENCY_DOWN 可能被错归因为回执错误，设计补充专属异常类型并增加隔离反例；这属于最终候选修正，旧候选及证据保留，不混用源指纹。曾暂把恢复读取插入 cancel 而非 poll，在扩大验证前定位并修正；cancel 原布尔合同保持并由新增进程恢复测试检查。

这是接收证据和安全状态查询，没有持久可执行 payload、队列业务自动恢复、command/job 关联或浏览器持久任务索引。依赖前序 owner 协议，不是可直接套旧 release 的独立两文件补丁；后续限定发布需明确依赖闭包。保留删除策略与跨库交付仍待完成。

## 验证记录（保留失败）

- 修前两项以新接收接口验收，均因缺 receipt_store 参数失败；属于缺失接口反例，未冒称观察到原队列丢数据的故障注入。
- 最初2项通过；扩大20项通过。新增真实排队子进程的首次21项为20过1失败：测试先把 socket.socket 换成函数，后导入 SDK，破坏 ssl 的类继承，worker 未进入合成业务。这是测试初始化问题，保留日志/XML；改为先导入既有客户端，再禁 socket，21项全部通过，未放宽产品断言。
- 首次累计运行误用受限默认环境，原 HTTP 测试出现失败后停止本轮已按命令/父子身份核对的4个 Python 进程。保留不完整日志；未得到完整失败诊断，不据此宣称网络根因或累计通过。确认旧进程退出后按正常权限审查重新执行隔离候选，允许原测试 localhost/socketpair，无真实 provider。
- 正常权限首候选与最后新增专属异常反例后的最终候选分开封存。最终命令、计数、源 SHA 和任务门禁见下方完成记录。

## 完成记录

- 最终专项 `python -X utf8 -m pytest tests/test_job_admission_recovery_loop39.py -q --junitxml=...`：22/22，2.53秒；隔离 SQLite、Event/线程、3种回执阶段的真实子进程退出及真实 running+queued 子进程退出均过。只读不建库、不重放、跨用户隐藏、游标/HTTP适配、拒收/提交/开始/终结故障、排队取消占位、RAM淘汰及异常归因有对应检查。
- 从实际 release 重建的最终候选67源（37新增）/80模块：`python -X utf8 .dev-run/architecture-loop39/run_candidate.py`，**2216项=2212通过、4既有跳过、99既有警告**，控制台354.95秒；XML时间以原件为准。专项22含在累计内，不相加。191个 jobs/HTTP/command/Run/owner 关联用例从最终XML提取，未另算执行。loop新增累计1351。
- 第一正常权限候选（专属异常修正前）2215项=2211过4跳过，363.98秒；旧源、旧21项测试、XML/日志与门禁独立封存，不冒充最终新源的验证。
- 最终离线门禁8类39检查满足，11模型/10工具准入、65受控transport；**release_eligible=false**。模型/工具响应受控，真实模型/地图新增请求0。执行协议与spec摘要保持，没有改模型/Jev/阈值、检索或排名配置。
- 最终运行出现一次30秒 faulthandler，主线程栈在 `source_binding/_file/read_bytes`；随后全通过，不将该栈当成已定位的网络/异步首因。保留完整日志，未为此更改超时、断言或产品逻辑。
- 单个既有产品文件及新增模块以SHA绑定；其他65产品源、前79测试模块、worker pool/原取消/账户/容量方法及默认容量均核对保持，实际release源/manifest与受保护配置SHA、受管身份记录及3/25计数不变。没有声称新的线上存活或长期稳定实测。

复核命令：`verify_compatibility.py`、`finalize_result.py`、`archive_evidence.py`、`verify_evidence.py` 位于 `.dev-run/architecture-loop39/`，均以项目虚拟环境 Python 执行。[证据清单](evidence/architecture-loop39/evidence-sha256.json)含最终源与限定文档、原失败/未完成运行、首/最终候选、XML、门禁及复核脚本。PROJECT_MEMORY 仅保存全文件SHA与已读的当前索引摘录，不复制旧私密资料。

## 发布与后续

D1 维护影响仍待用户明确同意，本轮没有应用其单文件候选、停启服务或重复提问。没有生产数据库/schema/账户改动、真实模型/地图请求、生产资料外发或浏览器重试。固定域名/data-prod/8001/命名隧道/网络保持，旧4次真实请求额度不复用。11项与心跳继续 ACTIVE，局部单元不作为整体完成。
