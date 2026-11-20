# 第二十四轮：有界只读公共观测比较

2026-11-02，Asia/Shanghai。先读PROJECT_MEMORY、11项loop方案、架构审查及逐项台账，承接loop23及实际release `20261013-002655-93aa2b`。本轮推进A03的版本比较前置合同和A09证据关联，**只比较两个owned Run已采集的规范公共观测，不称完整计划版本、提交产物或恢复已完成。** 无模型/排序/阈值/检索/Jev/预算更改，无真实provider、旧4次复用、生产资料外发、迁移/部署/重启。

## 依据与独立只读审查

loop23仅新查询写观测：整日缓存、确认点、revise第二execute不写新provider观测。loop20还会重编号并改变最终day_signature，原持久化观测保留采集时position/signature。task.version不唯一对应一次生成；同一Run有输入和最终等多次state CAS，最终state先于STM/命令完成。故不能把两Run增量差集当成计划增删，也不能凭最后receipt推断产物已交付。

独立只读审查记录 `.dev-run/architecture-loop24/review/design-review.md`。选择可独立验收的只读比较，完整PlanArtifact的显式final标记、不可变run/revision身份、状态/响应/终态关系及对缓存/确认/修订的证据映射留待下一单元，避免复制model/presentation中的原始文字/地址等。

## 接口与数据合同

- RunJournal增加compare_observations(user_id, conversation_id, left_run_id, right_run_id)，返回明确scope的比较或None。Run ID只允许既有1–80位opaque格式；非法调用参数固定ValueError。缺文件/旧表无Run/任何一侧未知或不属owner/cid统一None，不泄露哪一侧存在。旧Run但无观测表可返回两个空侧及未知task绑定，不创建/migrate表。
- 一次mode=ro/query_only SQLite只读事务同时读取两侧owned Run及全部观测，防止两次查询跨不同提交快照。相同Run允许自比较；读取不初始化agent、模型、索引或业务，不运行owner归档或回放。
- 两侧各≤32条、单payload≤256KiB、总payload各≤1MiB，采用loop23工程上限。SQL返回至多2*MAX_RECORDS+1条，不为原始行额外排序，校验后在有界Python投影排序；在SQL投影中阻止超限payload整段进入Python。超行数/字节、坏JSON/schema/绑定hash/稳定ID均固定RunJournalUnavailable，不能截掉多余记录后继续比较；这不是任意损坏数据库下的硬墙钟时间保证。
- 每条仍使用loop23严格decode：只含已验证公共点、原道路几何/原时间或固定lookup状态，无原查询/地址/URL/用户定位/provider自由文字。比较不扩展白名单；原采集day/position/input_signature/task/version保留，不映射为修订后的最终位置。
- 每侧从全部观测提取task_id/version绑定。无观测即binding_unknown；混合task或版本即mixed_task_bindings，不能默选第一条。两侧明确不同task时different_tasks，返回非可比摘要及空entries；不跨任务对齐。状态只使用固定Run枚举，不从running/cancelled/interrupted推断业务完成或证据当前有效。
- 两侧同task可比较其原始采集键(kind,day,position)，任务版本可不同或相同；版本不是产物唯一ID。只有一侧观测时明确only_left_observed/only_right_observed，缺侧用not_observed，**不输出“删除/新增计划点”或“取消后未保存”**。空侧不足以确认task一致，仍可展示单边采集记录，comparison_status=insufficient_observations。
- 双侧记录分别返回input_signature_equal及payload_equal（规范公共观测序列化的精确相等，包含原时间/selection状态），原input变化明确标为different_inputs；这不是质量分数、参数优劣、计划等价或减排收益。不按最终位置或公开名称推断同源，不刷新来源时间，不自动选择新旧侧。
- 返回每侧run_id、固定status、观测数及绑定状态，以及有界记录/原hash供审阅；不返回owner_epoch、claim_token、本地路径、请求原文、完整预算或私有资料。自比较左右对象独立，调用方修改返回值不改变DB或另一侧。

实现中独立反例已复现：Python字典相等把合法canonical JSON的120与120.0视为相等，与本接口“序列化精确相等”合同不符。payload_equal明确比较canonical(payload)文本；不能比较含Run绑定的整条payload_sha256，后者跨Run必然不同。保留独立修前失败并新增正式回归，不改变原数值/签名/来源时间，也不改比较为质量评分。

并发快照夹具明确仅在隔离测试库启用WAL，允许reader持有快照时另一连接合法提交。原夹具遗漏该条件，在默认DELETE下reader锁会挡writer commit，SQLite trace callback吞异常，造成下一次count断言失败；保留失败和旧夹具，修正测试条件并显式收集callback错误，不改变产品数据库journal_mode或只读事务合同。默认DELETE模式仍按SQLite锁语义执行，不宣称所有模式可无阻塞并发提交。

## 验证、发布与回退

先冻结run_journal.py及SHA，编写修前真实反例：实际受控两轮/含缓存或确认的Run没有可调用的比较端口；空采集侧不能知道task/version。完成接口后验证一次只读快照、跨owner/cid/未知统一、缺库旧表不创建、不触发agent/provider/owner归档；严格bad hash/JSON/metadata、跨task/混合绑定/空侧、相同/不同输入、源时间/分段完整与输出隔离、超数/超字节无截断。保留缓存、确认/重放、有限修订原采集位置的实际回归；测试用正常隔离schema/账号、受控provider和本地子进程，不额外调用真实服务。

相关与actual-release限定候选回归、8类39foundation、源码/原release SHA及diff/真实失败/复查归档；工作区其他dirty不扩包。仅新增只读方法和比较模块，不新增schema、API路由、UI或自动恢复/启用策略。未部署/迁移生产/重启，greenagent.top/data-prod/8001/命名隧道/网络与既有受管限制保持。回退恢复冻结journal并停用新增模块，不删除任何Run/观测/用户数据。完成后写operations、更新PROJECT_MEMORY及逐项台账；11项未完成，心跳ACTIVE。
