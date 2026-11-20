# 第二十五轮：本轮最终公共方案快照与CAS原子关联

2026-11-02，Asia/Shanghai。承接PROJECT_MEMORY、11项loop方案、架构审查、逐项台账及loop23–24。实际release仍`20261013-002655-93aa2b`，其他dirty不扩包。本轮推进A03/A09的可独立验收前置：**显式本轮final公共投影与最终state CAS/receipt同事务，支持本人只读重开。不是完整PlanArtifact、交付证明、自动恢复或完整计划版本比较。** 无新增真实provider/旧4次复用/生产资料外发、模型/检索/Jev/排序/预算变化，不部署/迁移生产/重启。

## 依据与独立设计审查

独立只读审查见 `.dev-run/architecture-loop25/review/design-review.md`。core先保存推进后的输入state，再执行城市日程，只有最终_itinerary_model回填后再保存才代表本轮final公共投影。最终state仍早于STM/命令保存及Run终态，task.version也不唯一生成轮次，不能监听任意receipt或只用task/version当产物ID。

实际兼容形态包括：正常结构化/legacy；固定provider异常降级可能只有空days/0 verified/partial=True而没有task头、requested计数或proposal_format；0/0 legacy的raw coverage.partial可能False，但领域/Run仍partial；确认点合法user_confirmed，不能当新point acquisition编码；leg没有独立查询时间，day.observed_at只是原Unix日快照时间；缓存/确认/修订可有完整公共点但没有新采集，修订后的position/signature还可能变化。禁止复制model/presentation原文、地址或私人起终点。

## 显式最终写入与事务

- ItineraryHandler.finalize仅在有model时设置私有_public_plan_final=True标记；不改变对外响应字段。core只在该标记明确为True且最终model已放入state后，调用store.save(..., final_public_plan=True)。其他state保存、导航读取、普通路由及旧适配器默认不写快照；保留旧三参数调用。
- final_public_plan为严格bool，默认False；True要求同Run、同journal、owned user/cid、guarded StateSnapshot及同原task-state DB。writer只使用save现有conn，不调用journal._connection/executescript或第二连接；Run.start的原schema初始化增表，事务内不DDL/不隐式commit。
- 在原CAS写入与agent_state_commits receipt之后，从**当前conn已写入的state JSON及revision**构建，不能继续用可变内存state，防止json.dumps之后内存改动产生分叉。核对active travel task/user/cid/id/version/status及Run原owner_epoch/running，path和实际conn数据库一致；前后检查停止。错误/冲突/取消回滚该次state、receipt和snapshot，先前输入state或已完成观测不回滚。
- 新表agent_public_plan_snapshots：snapshot_id稳定为run_id+固定travel/final_public，run_id UNIQUE、task_id/version、state_revision、payload_json、整体绑定hash、created_at。hash覆盖身份/run/task/version/revision与规范payload，防损坏而非恶意DB签名。相同记录可幂等核对，不覆盖旧快照；同Run不同revision/payload固定冲突，不用task/version冒充唯一ID。

## 公共投影及证据关联

- 纯规范投影只保留最终journey的日序、原day_observed_at（若有）、已核验公共point（使用loop23 public_point，允许user_confirmed）、原相邻leg的固定status/类型/距离/时长/完整道路几何、固定未完成状态/数量、公开覆盖计数及固定missing_fields。最多90天、8点、4段，payload UTF-8≤1MiB，不截断道路；日位置/点来源时间保留，不接私人GPS/起终点/酒店/自由候选名称/地址/URL/步骤/模型说明/画像/Wiki/报告或碳总量。
- 把loop23道路规范投影抽为共享public_leg，原encode_observation仍使用相同规范JSON/来源时间合同，旧观测重建hash保持兼容。快照直接投影公共点/段，不伪造新acquisition；没有leg查询时间时保持unknown，不补now或把day时间冒充leg时间。
- 从同事务读取当前Run完整有界观测，严格decode/大小/hash验证；只把与当前task/id/version一致的原采集metadata列入acquisitions_for_task_version。其他绑定不混入此快照，不声称同Run唯一任务。最多32条、单256KiB/总1MiB，无截断，原位置/input_signature/hash保留。
- 最终每个point/leg仅在同日、同规范公共值与上述采集记录精确匹配时附acquisition_ids；原记录位置可与最终位置不同（有限修订），显式保留两者。匹配只是同Run同task版本的公共值对应，不是独立支持/新鲜性证明。缓存、user_confirmed或旧release来源无本轮匹配时为空，不能填造查询或刷新来源时间。所有本轮采集refs另列，包含被修订排除的lookup结果，不把它们都声称为最终计划的支持。
- task与正常journey头必须一致；固定零证据降级可缺journey头，只从owned task/CAS绑定，标无公共证据。0/0即使raw partial=False也不标完整。公开覆盖complete仅限已标示公共点/相邻段且有证据、计数完整，缺计数/点/段、预算/unplanned/invalid情况保持partial/unavailable；不冒称整趟可行性、开放预约、已提交回复或节能收益。

独立纯codec审查已保存3项直接合同反例：合法2点1路投影追加明确unresolved、unloaded_place_count或unloaded_leg_count，原coverage计数未变时曾误标complete。未证明正常应用生成此矛盾shape，不包装成线上故障；快照必须把任何日的显式未完成项纳入partial判定，不能只信计数。先保留失败再修复并纳正式回归。审查者随后服务用量限制中断，未完成的独立审查不称通过，主执行器继续隔离验证。

## 只读重开与校验

- RunJournal.public_plan(user_id,cid,run_id)使用mode=ro/query_only单事务，不初始化agent/store、不创建/migrate表、不归档owner。缺文件/旧表/未知/foreign统一None。仅返回规范公共快照、稳定ID/绑定hash/state_revision和原固定Run状态；不返owner_epoch、claim_token、路径或原state文字。
- 验证稳定ID、canonical JSON/整体绑定hash、同run/revision的guarded receipt、引用采集记录的原hash/绑定及每项精确公共值对应。大小超限在SQL先NULL，不把大串读入Python。坏schema/JSON/hash/丢receipt/坏refs固定RunJournalUnavailable，不能静默返回半份。
- 明确stage=state_committed，response_delivery=unknown。Run running/partial/cancelled/interrupted或done均不自动证明浏览器收到回复；state已经提交后随后失败不删除快照，也不回滚既有业务。这里只读历史快照，不自动注入当前任务/重置预算/重放写操作。profile/wiki revision及Decision/full artifact关联仍待，不填假版本。

STM失败沿用原合同：无command_id可返回partial；带命令幂等ID时不能保存合法命令结果则原样CommandUnavailable/Run failed。两者均不把先前已提交快照升级为交付证明。正式专项首批误把带command_id场景当无命令partial，保留该夹具失败，改为分别验证两条原合同，不改产品完成状态绿化测试。

## 验证、发布与回退

冻结5个既有来源（core/demand/run_journal/handler/observations）及SHA，修前实际正常城市与后续编辑无法读到不可变final公共快照，保存真实失败。覆盖正常/partial/invalid/零证据、缓存确认/修订关联与原时间/几何、同事务receipt/revision、第二提交冲突、从已序列化state构建、CAS/触发器/停止/终态/跨scope回滚、无原文/地址/URL/定位、旧表只读、坏hash/refs/大小无截断及真实子进程重开。正常隔离schema/账号与受控provider，无真实外部请求；相关/actual-release限定候选、8类39foundation及独立窄审/SHA/diff/真实失败归档。

不整包上线。未部署/迁移生产/重启，greenagent.top/data-prod/8001/命名隧道/网络及受管限制保持。回退恢复5冻结来源并停用新投影/接线，保留新表与Run/观测/用户数据，不删除记录释放自动重试。结束前operations/PROJECT_MEMORY/逐项台账区分设计/实现/验证/部署。11项未完成，心跳ACTIVE。
