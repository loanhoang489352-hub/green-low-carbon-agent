# 第二十一轮：所有者存活证明与中断归档

日期2026-11-01。承接四份入口、loop20及actual-release `20261013-002655-93aa2b`。本单元补A03的进程中断识别与持久化fence，不称业务自动续跑/完整恢复或保留治理完成。生产仍只读基线；本轮仅隔离合成验证，无真实模型、地图或旧4次额度复用。

## 目标与依据

当前agent_runs存owner_epoch但不能证明另一个epoch已死；command GET只能pending，start/claim也不会有界整理可证明中断。不同epoch、PID变化、时间过期都不能代替死亡证明。保留原不盲目重放、CAS/同库receipt与终态谓词；已提交的state/STM/其他库副作用不回滚。

## 设计合同

- 新`agent.run_ownership`管理进程生命期OS非阻塞文件锁。正常32hex随机owner_epoch在本机临时目录固定子目录中持有一个不可继承FD到进程退出，强引用cache有界（128），不因单Run结束释放。锁文件名/头仅固定协议及epoch hash，不写用户、路径、对话、密钥。非UUID旧自定义epoch保持legacy无证明，不猜测存活。共享本epoch所有DB不增加FD；不在本单元删锁文件。
- 新增幂等`agent_run_owners(owner_epoch, protocol_version, host_key, lease_key, created_at)`，host_key为本机hostname摘要，lease_key由epoch摘要确定；API不返回这些字段。只有持有锁后才注册。文件创建O_EXCL，禁接管既有同epoch文件；路径受固定目录/普通文件/非链接检查，FD不继承。锁/权限/格式/不同host/缺文件/旧表不具证明，不能标死；注册失败拒绝新有编号命令或Run，不静默降为无保护。Windows用msvcrt非阻塞字节锁，POSIX兼容实现单列待验证边界。
- probe不创建目录/文件、不写字节、不改DB，临时尝试锁：busy只表示owner lease仍持有，不保证Run有进展；取得锁且协议头/hash完整才证明旧所有者不再持有。权限/未知错误返回unknown。读取状态不基于年龄/PID，不发provider或启动agent。保持探测锁直到中断事务结束，避免并发恢复争用；GET只投影、不补写回执。
- RunJournal.start先注册当前owner，再对同owner账号/会话至多20条旧running做有界reconcile：仅已注册协议、同host、持有死亡证明时在同事务把running改interrupted/error_code=OWNER_EXITED；若可选commands表存在，只将同run/owner/account/cid且claimed的记录一并interrupted。原steps/budget/state receipts/body/数据库版本保留。已terminal/无证明/存活/其他owner账号会话不改。晚到step/finish/state提交继续由原running谓词fence，不回写成功。
- CommandLedger.claim先登记租约再claim；重复同指纹编号时仅对该旧命令作有界中断核对（含尚未绑定Run的claimed），不重新执行、换token或编号。不同指纹仍直接冲突。完成的合法artifact依旧按原终态/hash规则读，不因旧进程退出降级。
- 鉴权GET继续mode=ro/query_only，不写schema/不初始化agent；新增interrupted状态与固定恢复说明。已持久化interrupted直接返回；仍claimed/running但有确凿租约退出证明时只读投影interrupted，注明状态尚未归档。给出固定末个已保存阶段/已保存步骤数/同库commit数（受限查询），不输出原任务、标签、epoch、token、路径或原始异常。无Run的claimed可同样只读识别。没有所有者表/缺锁文件/未知证明仍pending，不把legacy旧数据自动改成中断。
- 页面仅为interrupted增加固定说明：服务上一轮中断，已保存内容可查历史，需要继续由用户明确新发一轮；没有自动POST/重试/续跑，无UI模型/实现细节。既有历史/候选确认/账户失效/停止/新会话语义保持。

实现核对补充：同一死亡owner可能有多个Run，恢复事务只获取一次该epoch的证明锁并缓存到事务提交，避免同事务重复锁误判为held；同进程再次注册时核对持有FD与当前文件inode/dev，临时文件被清理或替换则阻止新准入。公开步骤/receipt查询最多1024行并显式返回progress_query_limit，数量表示保存记录而非真实外部调用次数。未完成业务及未完成步骤保持原值，只Run/claimed命令归档为interrupted。

## 验证与发布边界

先冻结run_journal/commands/web三个修前SHA，保存两个真实反例（子进程写claimed/running后退出，GET仍pending；新Run不会将已证明旧Run归档）。隔离SQLite正常构造、真实子进程持锁/被终止及重开，验证活进程/死进程/旧格式/缺文件/坏header/权限/host差异/并发恢复/事务回滚/20条界限/同Run原提交保留与fence、无绑定claim、完整结果不降级、GET无DDL/DML/路径泄漏/agent初始化/网络。子进程均合成临时库，不终止生产进程，不主动探测生产用户行。

相关回归、actual-release限定候选、任务foundation/SHA/diff/备份来源/失败记录归档，测试数量以实际XML记录。无新模型参数/检索/Jev排序启用。回退仅撤销本单元接线/新增模块与UI文案；新增owner表/interrupted记录保留兼容读，不删除用户数据或盲改回running。未部署/迁移/重启，不消耗既有受管重启额度。完整业务继续、观测/产物恢复、跨库协调、保留与回收、其他领域/门禁/独立质量/真实服务/先审/实测仍待；11项未完成，心跳ACTIVE。
