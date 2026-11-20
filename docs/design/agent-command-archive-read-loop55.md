# 长历史下命令恢复读取的容量与损坏门禁（第55轮）

日期：2026-11-10，Asia/Shanghai。承接第53轮完整历史归档及第54轮真实受管状态限制，推进A03命令幂等恢复与A11验收门禁。本轮在改变代码前写入设计；实际实现、验证与未部署状态见[实施记录](../operations/agent-command-archive-read-loop55.md)。

## 依据与问题

- 已读取PROJECT_MEMORY、11项循环方案、revision audit和逐项台账；当前无另一执行智能体。实际release仍为20261013-002655-93aa2b，完整Run/command协议尚未发布，不把root累计dirty整体上线。
- `agent.commands.read_command_status`的冷读取仍直接SELECT完整payload并json.loads。历史专项已使归档不再只剩50条；历史显示及STM已有16MiB边界，这个恢复入口却未在SQL取值前应用同一边界。
- 其列表扫描直接对消息、metadata调用get；异常列表元素、非对象metadata、过深JSON/结果可能抛出AttributeError或RecursionError，绕过固定CommandUnavailable/不可信产物unavailable合同。
- `_verify_payload`未先确认value及payload是对象，合法JSON但非法结构可能绕过CommandConflict归一化。不能把结构坏产物当作已完成回答，也不能因此重新执行业务。

这是代码层可复现假设，尚无生产发生率证据；不读取生产会话、定位或账号，不将合成修复收益当真实答案质量。

## 本轮范围与方案

仅修改`src/agent/commands.py`：增加与现有归档相同的16MiB常量，冷读SQL使用CASE及UTF-8/BLOB字节长度和TEXT类型门禁，超限不向Python返回payload，不截断或删库。SQL身份JOIN仍先限定本人会话，未知/外人不解码、不泄漏损坏区别。

对取回归档要求JSON数组、消息为对象；assistant的metadata允许缺失/null或对象，其他类型明确不可用。继续扫描完整归档寻找唯一command_marker，不改标记、原文、SHA、终态、pending、receipt_pending及公开字段过滤规则；不退回热50条、不对坏条目盲目忽略后宣称成功。

`_verify_payload`先验证对象形状，并将过深结果的RecursionError归一化为CommandConflict；冷读取顶层将RecursionError归一化为固定CommandUnavailable。已有业务结果不符/重复/缺失仍返回unavailable，不引入新恢复或自动重放。

16MiB沿用现有历史显示/STM容量，不新增模型、检索阈值、排序或运行预算选择。本轮不修改STM写入/热缓存、Run表、任务版本、持久化队列、跨库事务与清理策略；活跃路径的STM读取上限及跨库保留闭包作为后续依赖。

## 验收与证据

1. 冻结现有源码、测试、实际控制器和上轮674个release/保护文件SHA；保存commands修前字节。新测试用隔离SQLite及合成标记，不初始化agent/模型/地图。禁止外网/生产DB，子进程仅原回归已声明冷读合成脚本。
2. 真修前红：非法消息/metadata和深归档须走固定错误；超限归档须在解码前阻断。保留失败输出，再实现。
3. 正常：done/partial/waiting_user、claimed待封回执、第一轮产物位于100/1000轮历史、Unicode、返回副本/只读、旧无metadata消息、公开过滤。
4. 边界：SQL字节长度恰好16MiB通过、+1拒绝、UTF-8多字节按字节判定；未知/外人同形；重复/缺失marker不伪造成功。
5. 异常：非数组、非对象消息/metadata、BLOB、坏JSON、深JSON、非对象产物payload、深结果、数据库故障；固定错误不包含原文/路径。旧命令/Run/取消/长历史相关回归保留原测试字节。
6. 来源绑定：修前/修后模块实际加载路径和SHA；逆AST证明仅允许常量、read_command_status、_verify_payload改变。如依赖未闭合，则限定为本地已验证，禁止以根目录测试证明实际release能力。

## 发布、回退与未完成

### 验收中发现的旧用例冲突（实施前补充）

首轮相关回归在第8轮`evicted`分支出现失败：该分支仍假设超过热50条会使持久化命令产物丢失，要求CommandConflict；11月7日历史专项已明确完整归档不再按热窗口删除。先保留整轮失败，再使用本轮修前commands与相同当前STM单独复跑该原用例，以区分本轮回归和历史合同变化。只有修前同样失败且确认没有再次执行业务，才把这一分支改为验证原产物可恢复、replayed为真、模型/工具执行计数不增、热缓存仍50而归档为54；其余损坏/删除分支仍必须CommandConflict。本轮范围据此仅额外允许这一既有测试函数分支修正，并保存原测试字节/逆AST，不删除或跳过旧断言来掩盖新缺陷。

同轮另有23个接收回执用例失败：测试自身切换tempfile.tempdir以隔离lease，harness每次重算允许目录，误把同一测试的SQLite tmp_path拒绝为越界，部分后续读因接收未发生而失败。保留首轮272过/24失败和原driver；将允许的原始系统临时目录在审计钩子安装前固定，仍只允许本轮目录和该原始临时目录，不添加生产路径。之后重跑完整相关集合，不能将原失败轮算作验收通过。

STATE损坏及可信当前归属/加载预算仍未解决；不复用历史PID/计数修文件，不扩大D1/D2一次维护，不重试曾被自动审批限制的监听进程族核验。本轮不操作生产或部署。

本地回退仅还原本轮commands差异（用修前字节/逆AST核对）并放弃新测试，不覆盖其既有dirty。上线需完整Run/command依赖的限定候选、测试、SHA、备份/回退及可信受管门禁。11项未完成，automation保持ACTIVE。
