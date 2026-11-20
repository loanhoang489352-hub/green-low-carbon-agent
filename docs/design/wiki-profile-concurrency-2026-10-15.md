# Wiki 受控更正与画像并发写入收尾方案

日期：2026-10-15。状态：只读审查完成，主智能体已协调文件归属，按本文实施；尚未部署。

## 目标与范围

确保用户确认 Wiki 更正后，交互统计、兴趣学习或已经读取旧画像的聊天分支不会把新事实恢复成旧值。继续保留 token 身份隔离、修订冲突409、图谱同事务和显式清除语义。测试仅使用隔离 SQLite 与合成资料。

本方案也收尾 Wiki API/schema：家庭月水费上限应与当前规划器一致为1000元；避免网页确认成功但下一张规划被守卫拒绝。该范围不改变排放公式、不改生产数据、密钥、路由权限或部署。

schema收尾同时验证超大整数、NaN/Infinity与错误类型均返回输入错误而不是500；确认应用前/连接附加失败时连接也应关闭。显式清空列表字段在主画像中保留清除标记，在家庭派生快照中应表现为空列表，不能产生旧设备或旧行动回填。

## 已核实的代码证据

- `UserProfileManager.update_profile()` 在事务外调用 `get_profile(refresh=True)`，随后组装完整 JSON，最后才进入 `with conn` 写入。这只能保护写入与图谱投影，不能保护读取到写入之间的事实变化。
- `update_basic_info()` 同样先读取后写；`update_eco_profile()`、`update_behavior_profile()`、`update_preference_learning()`、`record_interaction()`、`complete_onboarding()`、`increment_stat()` 从可变缓存读取完整画像后直接写回。`increment_stat` 的现有“原子操作”注释与实现不符。
- `update_conversation_count()` 的SQL列增量本身是原子的，但之后从缓存构造 `profile_data` 仍可能覆盖别的事实。`create_profile()` 使用 `INSERT OR REPLACE`，并发的“读不到→创建”可能替换刚写入的画像。
- 外部调用也存在更早的快照：`conversation_facts.apply_explicit_profile_updates()` 与渐进问卷把组装后的近乎整本画像传给 `update_profile()`；`energy.personalization.remember_confirmed()/remember_intake_status()` 传入旧行为/基础信息块；`inferred_updates.apply_inferred_learning()` 传入旧偏好学习块。单独给 `update_profile` 加锁或递归合并不能识别这些旧值与真正要改的字段。
- `wiki_edits.WikiEditService.apply()` 已在 `BEGIN IMMEDIATE` 内读取、比较 `base_revision`、更新当前画像并同步 `SQLiteGraphStore`。但它无法阻止事务外早已读取旧快照的普通写入在其提交后覆盖。
- 当前数据库连接池按线程缓存连接并启用WAL；锁住 Python 单个管理器实例既不能覆盖另一实例，也不能覆盖另一个进程，不能作为最终一致性保证。
- `EnergyPlanner._check_guards()` 对 `monthly_water_bill` 使用 `[0,1000]`，Wiki更正schema目前使用 `[0,5000]`，口径不一致。

这些是代码审查结果；尚未声称复现了生产真实丢更新事件，也不公开任何真实用户资料。

## 方法选择

采用一个短事务的 `UserProfileManager.mutate_profile(user_id, mutator)` 原语：独立连接、`BEGIN IMMEDIATE`、直接SQL读取最新JSON、在该快照上执行纯内存mutator、裁剪、有同事务图谱同步、更新JSON与列、提交、清理缓存。mutator禁止网络、模型调用、Wiki文件写入和跨数据库任务；这些在事务成功后执行。SQLite负责跨线程/实例/进程串行写；同字段按事务提交顺序决定，Wiki明确CAS仍拒绝旧修订。

保留现有公开方法签名和返回语义，改为向该原语提交操作，而不是构造旧完整文档。统计使用当前事务内计数；行为/偏好学习只改当前动作涉及的字段。创建改为不存在才插入；不会因为默认画像初始化而替换已有事实。失败回滚JSON与图谱，不确认保存成功。

外部已持有旧快照的计算分两类处理：

1. 显式聊天事实、问卷答案、家庭确认、问询状态、学习信号是可以重新合并的操作：保留本轮已解析的字段和值，提交短回调，在最新画像上重算去重/合并/证据。只在事务外解析消息，不在事务里再调用模型。
2. 兼容的外部通用 `update_profile(updates)` 仍表示调用者明确指定的patch；实现递归字段合并以保留不相关的兄弟字段。禁止内部主路径再用“传完整旧画像”表达部分patch。必要时新增可选 `expected_revision` 返回冲突，而不伪称任何任意旧快照都可以自动三方合并。

读取要返回深拷贝，避免调用方在正式提交前原地修改管理器缓存；不得依赖失效不完整的缓存来构造后续写入。2026-10-15联调审阅进一步收紧：普通get只SELECT当前JSON，读取其中已由主事务同步的graph，不在每次prompt读取时BEGIN IMMEDIATE或重写图谱；旧记录缺graph时仅返回内存中的空用户图谱，下一次合法mutation再同事务迁移。多实例缓存至少在写入入口全部绕过；核心个性化读取继续 refresh。已不存在的profile仍按原契约仅不存在时创建。

没有选择“只在Wiki确认时清缓存”，因为旧对象和其他实例仍存在；没有选择跨整轮聊天持有锁，因为模型网络等待会拖延用户更正和其他请求；没有选择最后写入整本旧JSON，因为它正是问题来源。

## 文件归属与实施步骤

1. 本文件先保存，通知主智能体协调 `user_profile.py`、`conversation_facts.py`、`onboarding.py`、`inferred_updates.py`、`energy/personalization.py` 的归属，避免与多轮修复同时改同处。
2. 首先实施不冲突的Wiki schema水费边界改为1000，并增加1000允许/1000.01拒绝的验证。
3. 经主智能体协调后实现 `mutate_profile` 与管理器写入方法；普通更新不自动创建身份或改变 `user_id`。校验或图谱异常必须回滚。
4. 将上述外部快照写入点改成最新快照回调。`profile_mining_skill.py`、`routers/onboarding.py`、`agent/core.py` 和 `graph/nodes.py` 的通用patch调用由主智能体核实：只明确字段patch可以保留；完整旧画像必须改为操作或CAS。
5. 跑针对性并发与原有画像/家庭/Wiki测试，再交主智能体集成，不自行部署。

主智能体2026-10-15已明确将上述五个实现文件交由本协作任务收口，后又授权处理`agent/skills/profile_mining_skill.py`和`server/routers/onboarding.py`两处旧快照；其他core和graph节点调用由主智能体协调。实现具体契约：`mutate_profile(uid, callback)->bool`，callback接收事务内最新独立dict，可以原地修改并返回None，返回dict表示替换，返回False表示无变化并放弃该次写入（方法仍返回成功）；回调只做本地确定性运算。通用patch采用递归字典合并，列表和显式None按调用者原意整体替换。读取始终查当前DB并返回独立对象，缓存仅保留兼容属性，不能作为事实写入来源；图谱投影仅在合法mutation事务中刷新。创建改为仅不存在时插入，身份字段强制使用方法参数。

两处额外调用的实施细节：旧挖掘辅助函数只把带原来源的候选节点合并到事务内当前graph，不再提交完整current画像；家庭快照只从最新主事实resolve，不从regex/LLM候选直接填计算参数。`/api/user/update` 保留明确字段patch的兼容用法；若提交的是带graph/statistics/user_id等元数据的整本回显快照，必须提供画像base_revision，事务内核对，不符返回409。身份、graph、统计与服务内部元数据不从回显快照写回；普通patch仍限本账号，并保留不相关字段。

兼容旧数据的SQL `conversation_count` / `last_interaction` 列不能因JSON缺同名字段而被普通事实写入归零。原语读取必要列；只有本次操作实际改变对话计数时同步该列，其他操作保留旧列值。

## 验证设计

- 用事件屏障制造：聊天读旧快照→Wiki确认人数4→聊天仅记录问题统计。最终人数仍4，统计增加一次；不能只按顺序调用模拟并发。
- 两个管理器/两个线程并发增加同用户计数，最终无丢增量；另一个用户数据不变。
- Wiki更正与聊天仅更新另一域/另一家庭字段时，二者均保留；更正与同字段明确新自报按实际提交顺序生效，旧修订确认返回409。
- 家庭问询“未知/跳过”与用户明确更正并发，不抹除其他已确认事实；null仍阻止旧家庭快照回填。
- 图谱写失败，JSON、统计和证据均不提交；不存在用户的重复创建不覆盖已创建记录。
- 返回画像被调用方原地修改不影响后续读取，直到通过合法更新提交。
- Wiki schema边界、匿名401、他人建议404、手写说明CAS409与已有40余条Wiki测试继续通过。

命令与真实结果在 `docs/operations/wiki-edits-concurrency-2026-10-15.md` 补充；未执行前不填写通过数字。全量套件中无关已知失败要单独标注，不能声称全仓测试通过。

## 回退与限制

不涉及模式迁移，保留现有JSON和图谱表。回退代码不会删除确认事实或人工Markdown；不得把数据库还原为旧备份来撤销并发修复。生产当前尚未启用本次Wiki改动，所有发布由主智能体按明确文件清单另行执行。

SQLite只允许单写者，本方案保证短事务一致性，不宣称分布式吞吐。调用者若主动提交某字段旧值且未带修订，其意图与“刻意改回旧值”无法区分；内部调用必须提交真正的本轮增量，不能靠通用字典合并猜测。多个数据库的快照刷新在主画像提交后进行，主画像事实优先，派生刷新失败需要诊断和重试。
