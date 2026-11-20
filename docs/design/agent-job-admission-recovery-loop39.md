# 第39轮：排队任务接收回执与重启后查询

日期：2026-11-04，Asia/Shanghai。承接第38轮；A03 局部实现，未部署。D1 单文件维护仍待用户明确回复，本轮不执行维护或重复催问。

## 问题与范围

只读代码显示，`chat_job_start` 在 `ChatJobStore.start` 返回后发 HTTP 202；任务、队列及事件仅在内存。真正命令 claim 要等 worker 获得槽位并完成定位补充后才发生。因此服务在排队期间退出，既有 command/Run 回执不能证明该任务曾被接收，旧 job 查询只剩 404。已有进程生命周期 lease 可辨别已退出 owner，无需以年龄或 PID 猜测。

本轮给 polling jobs 增加独立、无请求正文的 SQLite 接收回执：随机 job_id、认证 user_id、owner_epoch、固定阶段及时间。接收落盘成功后才提交到内存队列；落盘失败不开始业务、不回 202。获得真实 worker 槽位后先写 running，再执行现有 run。最终记录 done/failed/cancelled；终结写失败不能发布成功结果。保留原账户/槽位直到真实 worker 退出，取消不提前释放。

本轮只保留“接收过、是否开始、是否终结”的证据。请求/定位/事件/答案不复制进回执，不持久化可执行 payload，不自动重排/重放业务，不新建 Run 或修改 command 幂等协议。默认生产 singleton 懒加载回执存储；显式构造的旧测试/嵌入 store 可继续不带持久化，构造/导入不初始化数据库。

## 查询合同

RAM 中存在任务时沿用原结果与轮询。缺失时按认证 owner 查询既有数据库，严格只读且不初始化 schema。另一个用户、无记录、无数据库仍为相同 404。固定 terminal cancelled 可直接返回 cancelled；已终结但 RAM 结果不在时返回现有 failed 分支及固定说明，绝不以 done + 空答案伪装交付。

终结回执写完才将 RAM 状态对 poll 发布为 done/failed，防止成功结果先于落盘外露。恢复返回空 events，cursor 回显已验证的 after（初始为0），维持当前客户端游标单调，使旧页面能够显示固定终结原因；不声称恢复了任何丢失事件。

accepted/running 且真实 lease 证明 owner 已退出时返回 failed/JOB_INTERRUPTED，附 `receipt.state=interrupted`、`business_replayed=false`、`resume_mode=new_explicit_turn`；这是只读推导，不覆写历史。owner held/unknown 时只能说明内存状态不可取，不谎称退出或继续执行。返回字段保持当前 UI 能处理的 status/result/error/events/cursor；不返回 owner_epoch、用户 ID、数据库路径、原始异常或请求资料。

## 验证与回退

先保存当前源 SHA，建立修前反例；隔离临时 SQLite、受控 worker/Event、真实子进程 lease 退出证明，验证排队前落盘、拒收不执行、运行/取消/提交失败/终结失败、容量不提前释放、跨用户隐藏、RAM 淘汰、重启后 accepted/running 查询、活 owner/缺失证明、不重放及只读不建库。运行相关原 jobs/HTTP/command/Run 模块，再从实际 release 重建累计限定候选并执行现有任务门禁；不调用真实模型或地图。

新表只在首次接收时幂等建立于现有 dialogue_state 数据库；本轮只在合成库验证，不迁移生产。回退限定恢复 chat_jobs.py 与移除新增 job_receipts.py 的接线；表可保留，不删除用户数据。持久化队列 payload、command/job 跨库交付、保留清理策略与真实服务验收仍为待办。发布须独立候选、备份/回退及受管加载证据，不随 D1 整包上线。

本轮依赖前序 Run owner lease 及 SQLite 适配；两文件差异不是可直接套用旧生产 release 的独立补丁。未来发布先明确依赖闭包。仅查询已知 job_id，不增加浏览器持久任务索引或 command→job 查找，不声称浏览器重载后自动找到未完成任务。

内部回执错误使用专属异常类型，仅该异常映射接收回执503；业务层同名 DEPENDENCY_DOWN 不能被错报为回执故障。原业务异常处理保持。扩大测试后先保留已启动候选的结果，再重建最终候选，禁止将旧候选证据绑定到新源。
