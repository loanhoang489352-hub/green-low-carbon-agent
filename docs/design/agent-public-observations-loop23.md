# 第二十三轮：有界持久化城市公共观测

2026-11-01，承接四份入口、loop22及actual-release `20261013-002655-93aa2b`。范围为A03/A09第一个观测持久化闭环：已完成公共地点及相邻道路的规范化证据可在取消/进程中断后重开读取；**不接自动重放、旧结果复用或恢复UI，不称完整PlanArtifact或全恢复完成。** 无真实provider/生产资料外发/旧4次额度复用，不涉及K1–K4以外检索/Jev/模型参数。

## 依据与独立设计审查

现journey的on_observation只携带day/index/status/count，且normalized_name可能重复事件；完整point/leg只在本轮执行结束后保存任务state，进程中断会丢未提交的公共观测。新增独立on_evidence端口，而非把trace或任意presentation白名单当安全证据。独立只读审查指出：requested_name/address/自由文本/URL不应照抄；持久化失败不得被journey/handler通用降级吞成provider失败；写前后检查当前Run、事务内检查task/version；同逻辑key须幂等；缓存/修订不能伪造新provider观测。

## 数据与权限合同

- 原task-state SQLite新增幂等agent_run_observations表：observation_id、run_id、task_id/version、kind、day/position、input_signature、payload_json/hash、created_at。主键为run_id+固定domain/kind/day/position的稳定key，同Run同key同绑定/规范payload幂等，任一不同字段冲突拒绝。无额外用户/原prompt/画像/Wiki/原provider JSON副本。
- payload_sha256覆盖run_id/task_id/version/kind/day/position/input_signature与规范payload整体绑定，避免只校验正文却遗漏版本/签名损坏；这不是对恶意数据库操作者的认证签名，不替代身份/owner与事务校验。
- 每条保存前后检查相同Run owner/cid/预算取消；BEGIN IMMEDIATE事务内要求原owner_epoch/running及当前dialogue_state的active_domain=travel、owned active task id/version一致。只写观测表，不更新任务JSON或revision、不替代core原CAS。终态/旧版本/跨账号/别会话拒绝；先前已完成观测不随之后失败/取消回滚。
- 只接城市公共行程的明确on_evidence。POI只保留provider公共id/name/city/adcode/gcj02坐标、固定source/status、原verified_at和有限selection_status；重新校验公共名称、城市/行政码、坐标与时间。**不保存requested_name、address、用户约束、联系方式、定位来源、私密起终点、URL、模型/Wiki或自由异常文本。** 未匹配/歧义等非点结果仅固定状态/候选数量，不存原查询或候选自由文字。
- 相邻leg只保存经过有效点验证的原相邻端点及公共道路测量：固定交通类型、distance_km/duration_min、原polyline及geometry_segments（若有）。不存导航URL/步骤文字/票价/模型解释，不把缺段拼成新段；carbon计算/完整报告快照不在本单元。路线无效/缺失用固定状态，不假造verified。只接受合法相邻position+1，不把地点间直线当道路。
- 新鲜provider查询结束后立即发证据回调，在原provider try/except之外写库；即使下一请求取消，前一完成记录可读。selection-only/已确认点和整日cached复用不写新provider观测，修订第二execute不重复记录；leg若本轮确实新查，可带原已确认公共端点，但不刷新端点verified_at。时间保留来源原值，DB created_at只表示落库时间。
- 未匹配/未配置等固定结果以lookup_status标识，不把观测条数冒充实际HTTP次数；当前Run直接调用journal写入同样检查run_id和journal实例归属及提交前停止。读取验证稳定observation_id和所有字段的规范hash，不返回损坏绑定记录。
- 每Run最多32条，单规范payload≤256KiB、合计payload≤1MiB（UTF-8字节，不含元数据、SQLite页及索引），有限数值/严格JSON；超过即固定RunJournalUnavailable，不能截断道路后继续verified。容量是持久化工程界限，不调模型/排序阈值。写库错误/不合规观测必须穿透降级，StateConflict保持409，不能落模板完成；先前保存记录保留。

## 读取与恢复边界

新增RunJournal的owner/cid/run限定只读observations读取，mode=ro/query_only，不初始化agent或创建/migrate缺失表；旧表/缺文件返回空，错误固定异常，hash/绑定坏记录拒读。查询限1–32，返回规范payload/稳定id/任务版本/来源原时间；不返回claim_token/owner epoch/本地路径。可读取已取消/已证明interrupted/终态的归属记录，不要求当前Run仍活着；不把它们自动标为当前有效或注入新任务。

完整观测到新轮恢复仍需独立的显式用户意图、版本与输入hash匹配、证据有效期、剩余预算和产物关联合同；本轮不靠新Run重置旧预算、不重放写操作，也不增加收费API/请求。

## 实现中独立反例与收口

独立只读复查已实际复现两个P2边界，各有修前失败XML：道路子预算停止后leg仍为not_loaded，不属于已完成道路，不应发持久化证据回调；地点服务两次QPS限制返回既有provider_rate_limited，属于合法固定lookup_status，必须精确保留，不能误报落库故障。修复限定为仅verified/unavailable道路发回调，以及枚举补入已有provider_rate_limited；不放宽其他未知状态，不更改子预算、请求次数、重试或原partial语义。新增实际增强入口回归，证明已完成点仍可读、未完成道路不伪造记录、限流状态有界保存且Run保持partial。独立协作者复查随后因服务用量限制中断，不能声称完整修后独立审查通过；主执行器继续正常修复与隔离验证。

另一只读复查者承接窄审，两个原反例修后通过，并用原Run假时钟及INSERT authorizer独立复现第三个P2：提交前父deadline的RuntimeLimit被证据端口通用Exception错误包装为存储失败。端口须原样传播RuntimeLimit和RunScopeError，与StateConflict保持一致；实际存储失败仍置journal_incomplete。JobCancelled继承BaseException本已穿透；另加真实提交前取消/父预算回归，保留先前完成点且失败插入回滚，不改变时间/调用上限。

累计候选中既有stale_selection及依赖它的foundation gate失败，独立单例复现确认第四个兼容问题：旧确认适配器保留day.city=杭州，新鲜provider点city=杭州市；两点各自行政码合法，同城leg却因原始字符串相等检查被拒。只采用现有journey._city对同城判断规范化，仍分别严格校验来源和城市/行政码；规范payload保留两端原city文本与原时间。追加两端别名方向正例及合法异城/行政码负例，不改既有选择/旧按钮/重放/请求次数合同。首次累计失败及独立单例完整保留，修后重新构建限定候选，旧失败不覆盖。

## 验证、发布与回退

先冻结run_journal/handler/journey三个来源及SHA，记录修前真实反例：首点已完成后第二点取消/进程结束，存储仍无可读公共证据；规范完整成功路径没有观测记录。隔离正常schema/账号、受控公共provider，真实子进程中断/重开，验证点/段即时保存、旧schema只读兼容、hash/身份/版本/终态、幂等/并发、故障传播/事务rollback、容量/无截断、坐标与原时间/分段几何、无私人字段、缓存/修订不伪造查询、原state revision/模型/tool/HTTP次数不变。新增端口默认None维持直接build_journey/无持久化Run兼容。

相关与actual-release限定候选回归、8类foundation、独立复查与失败/源码SHA/diff归档。未部署/迁移生产/重启；保持greenagent.top/data-prod/8001/命名隧道/网络、受管重启限制及其他dirty。回退仅恢复三冻结来源并移除新增接线，保留新观测表/用户数据；不得删除观测/Run以释放命令自动重试。11项仍未完成，心跳ACTIVE。
