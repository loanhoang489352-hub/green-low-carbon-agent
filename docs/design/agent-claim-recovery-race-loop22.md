# 第二十二轮：中断恢复事务重读命令，保留并发完成产物

2026-11-01。承接四份入口、loop21及实际release `20261013-002655-93aa2b`。在继续公共观测持久化之前，独立只读审查发现可复现的A03命令恢复竞态，应先修复这个依赖。仅限定修复、隔离合成验证；无生产迁移/发布/重启、真实provider/旧4次额度复用，检索/Jev参数及新K1–K4审批与此分开。

## 依据与范围

协作审查者只读审查loop21，在`.dev-run/architecture-loop22/review/`保存真实子进程最小反例。`CommandLedger.claim`首事务读到claimed且未绑定run_id，随后旧worker在恢复新事务开始前bind。`_recover_claim`仍按旧record.run_id=None决策：

- 若旧owner随后退出，命令被标interrupted，但实际Run仍running；GET反而pending。
- 若旧worker已bind、保存有效STM产物并Run done后退出，而命令完成回执仍claimed，恢复前GET done/receipt_pending=true；重复claim会把命令误标interrupted，Run仍done，GET退化unavailable，丢失合法完成回执的可读性。

这是正常并发窗口，不需要客户端伪造token或改生产DB。先冻结commands.py及测试源，保存两项修前失败。独立复现脚本仅使用合成SQLite/STM/临时租约与夹具子进程，不外发资料。

## 修复合同

- 保留现有OS owner proof、同库BEGIN IMMEDIATE与running谓词，不用放宽完成hash或重放业务来绕过冲突。
- `_recover_claim`在新恢复写事务中重读同user_id/command_id的当前行；核对原request_hash/claim_token/owner_epoch一致，缺行或身份改变为CommandConflict。读取当前status/最新run_id/conversation_id，再进行分支，不使用首事务旧绑定值。
- 当前行已terminal/done/partial或同当前owner时不归档；仅仍claimed且有确凿exit proof才继续。关联run必须同user/cid/epoch；新绑定running时在同事务同时归档run+command，不出现只改命令。run已done/partial保留，让原staged产物/hash恢复路径完成；failed/cancelled/conflicted保持原错误读取，不假设可重做。
- 同owner已interrupted run可补归档仍claimed的命令，必须同proof/scope；没有run表/缺关联/不同epoch保持unknown或现有安全错误，不能修改不相干记录。
- 任何命令行身份变化、不一致或终态不能覆盖；同事务失败rollback两表。owner proof保持到commit，保持锁文件/业务state/steps/receipts/STM不变。无额外model/tool请求，不重置预算。

## 验证与回退

基线两项真实bind窗口反例全失败后修复；新测试在claim与_recover_claim之间用真实子进程和Event/管道屏障制造run bind、run done/partial、活owner、终态失败、token/hash/epoch变化、并发恢复和事务失败。检查重复命令仍一个token，不可重做，合法artifact正文/地图与hash可读，旧Run迟到step/state写继续fence，错误不泄私密字段。接前loop21所有退出/readonly/回执测试、actual-release41文件限定候选和8类foundation gate；证据不只检查静态代码或镜像实现。

只改既有commands.py恢复方法/新增专项测试，不触其他dirty。若检查需更改owner proof或schema，先追加设计。归档修前SHA、独立复现、失败XML、修后/累计测试、来源hash和差异。回退仅恢复本轮冻结commands.py，保留loop21及所有新owner/Run/命令记录，不能释放旧命令给自动重试。本单元不解决完整观测/artifact恢复、保留治理或全部11项验收，不据此发布或关闭心跳。
