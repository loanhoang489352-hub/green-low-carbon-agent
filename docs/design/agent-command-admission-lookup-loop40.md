# 第40轮：原请求编号查询排队接收状态

日期：2026-11-04，Asia/Shanghai。承接第39轮，A03 独立局部单元。D1 具体维护同意仍待回复，本轮不执行停启/上线或重复催问。

## 问题与依据

页面 `ChatCommands` 已仅在 sessionStorage 保存认证 owner 与 command_id；重载后的恢复按钮只读 `/api/chat/commands/{id}`，不会保留请求正文。第39轮能凭 job_id 说明丢 RAM 后的任务状态，但 job_id 未进入这个恢复索引。worker 获槽、补充定位完成后才 claim command；因此排队/定位期间重载或服务退出，即使接收回执在库，原 command 查询仍404。这是接收与真正领域执行之间的可复现空窗。

## 实现范围

增加领域中立 `agent/job_admissions.py`：定义接收关联表及严格元数据校验、同事务只读查询投影；不依赖 server/app 或模型。新表只保存 job_id、认证 user_id、command_id、已有 request SHA256，与第39轮回执同库同事务插入。原表无需 ALTER，旧无请求编号回执不猜测回填。HTTP适配只传既有 command_kwargs 的两个已校验字段，不接受独立指定 owner/job/token/摘要的客户端旁路。

`ChatJobStore.start` 增加可选内部 command 参数；无编号旧调用签名行为保持。关联写失败不入队、不回202；提交失败仍按原路径保存 failed 回执。保留现有命令 claim/指纹冲突/结果核验/重放及容量取消协议，不抢先 claim command，也不新增业务重放。

只读 command 查询优先保留原 agent_commands 权威路径；只有无表或该认证用户/编号无记录，才在同一只读快照查接收关联，最多2行检测歧义。有唯一完整关联时：accepted/running 为 pending，并明确只有接收阶段、无 Run；真实 lease 退出才 interrupted，复用固定 interruption_summary且不重放；failed/cancelled 如实返回；transport done 但无 canonical command/结果只能 unavailable，绝不伪造回答。多关联、悬挂/跨owner/坏指纹/坏阶段返回 unavailable，不猜最新一条。旧库、无关联及其他用户保持原404。

关联可以一编号对应多个已接收 job，因为本轮不改原业务幂等准入语义；有歧义时拒绝推断。request hash 只作绑定完整性检查，不外发、不存正文。页面已有 pending/interrupted/失败恢复分支可消费，无需把实现细节加到用户流程；本轮不增加自动轮询、取消排队接口或浏览器持久 job 列表。

摘要在服务端从原请求白名单计算并原子保存；恢复查询只验证摘要格式与关联结构。没有保存原请求，查询不能重新计算摘要，也不宣称能识别任意数据库篡改后仍合法的64位摘要。持有 lease 只能证明进程仍持有执行权，pending 不等于断言某个业务 worker 正在运行。

## 验证与回退

先在隔离 SQLite 插入合成接收/关联，复现当前按请求编号漏查的两个反例。实现后验证实际 HTTP202接线、排队/定位前空窗、取消/提交失败、真实子进程退出后仅凭编号查询、活/未知owner、canonical优先及原完成结果、关联原子回滚、旧schema、跨用户/坏关联/多关联、只读不建库不改数据不启动agent；原命令/Run/jobs回归保留，不改旧断言。实际 release 重建限定累计候选，相关测试与离线门禁绑定 SHA；真实模型/地图请求0。

生产不迁移不发布。回退限定恢复本轮四个既有文件及去掉新增中立模块接线，表保留不删用户数据；未来上线先确认前序 owner/command/job 依赖闭包及受管维护。完整可执行队列、跨库交付、保留删除、无歧义重载后的排队取消与全部11项验收仍未完成。
