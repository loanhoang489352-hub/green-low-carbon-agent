# 第十八轮：SDK流创建、拉取与关闭的有界资源归属

2026-11-01，承接loop17/A03。先读长期记忆/loop/架构审查/台账及实际release，仍20261013-002655-93aa2b。只本地实施/合成验证；无生产迁移/发布/重启/资料外发，不追加真实provider或复用旧4次额度，固定域名/data-prod/8001/隧道/网络不变。

## 依据与方案

非流式等待已有限，但SDK stream的create/iter/next/close仍可堵住调用方。不能把每个next简单丢进池后由主线程close，这会在未知仍在途时并发操作同一SDK资源，创建迟到也会丢资源。采用一个worker拥有整个stream生命周期，复用loop17独立4槽位，同一资源只在该worker串行创建/拉取/关闭，不新建无限线程或队列。

- llm_wait抽出submit/ticket与共同有限信号等待，原非流式execute通过ticket保留合同。新增llm_stream，当前Run下创建lease；有界单项请求/响应通道，不预取下一段，不在worker写业务。native模型admission仍调用方一次，每次SDK创建仍只计一个transport，next/close不重扣。
- caller等待创建、每次next及正常close，均以已有native timeout与父剩余为上限，循环检查同Run。等待超时锁存LLM_WAIT_TIMEOUT，父deadline/cancel保持首因；不回退同步补请求。native create在限内抛普通异常仍沿用原重试，普通流故障保持既有回退。模型/温度/tokens/thinking/重试次数/排序/Jev/默认配额不变。
- worker在create返回、next返回与交付前复查停止/abandon。调用方超时/取消/consumer close仅发停止与唤醒，不跨线程强行close；worker从阻塞返回后丢弃迟到段，再串行close一次。槽位与在途占用一直保留到该worker真正退出（含close返回/原有软清理异常），不声称服务端已终止。
- 健康状态的close也有限等待；已停止/GeneratorExit清理最多等待一个既有轮询间隔50ms给合作close收尾，随后如实保留仍在途，不能等到SDK返回才响应停止。首个停止不被清理覆盖。消费者不拉取时worker检查父Run/剩余deadline，Run结束即清理；不自行多读或生成新的工具请求。创建/迭代/关闭都在同worker，避免Python generator跨线程并发关闭。
- 保留llm_in_flight与bound_sync_client_operations旧语义，另加llm_streams_in_flight及固定scope=bound_sdk_stream_lifecycles，涵盖创建/打开空闲/拉取/关闭。journal仅严格投影非负计数与固定scope，无schema；终态仍存快照，回调只改本地计数/容量。RuntimeLimit.may_still_run看两种占用，既有JSON/SSE/jobs固定错误投影复用。
- helper拒绝把已绑定stream交给别的Run或无Run消费；close仅做清理可脱离原Run。无Run保持原native调用/流行为，不冒称所有独立后台已受管。SDK资源close原有普通异常仍软清理，不把已回收本地lease解释为远端生成/计费已停止。中断/关闭等待超时不记success=true，普通完整非空EOF才记成功。

## 验证

先冻结4既有源码及SHA，保存create/next/close忽略timeout的真实反例。合成Event阻塞，finally释放并shutdown拥有的pool；覆盖创建/取段/close有限等待、取消/deadline/consumer close、迟到create/段不交付与close恰一次、无并发close、无预取、同线程/同Run/容量持有及恢复、空流回退的第二admission、原生错误/无Run兼容、指标与journal快照。已有loop15/16/17组合回归及实际release限定候选/8类39合同foundation，SHA/diff/失败/修正留档；foundation通过不等于可发布。

## 回退及边界

仅恢复本轮实际变化的4源码/移除新helper接线，不动其他dirty或Run/用户数据；纯JSON字段兼容旧读。线程不能强杀，阻塞close仍占容量并可能影响进程退出；OpenAI async总等待、第三方/无Run后台、跨库恢复/保留/有限revise/其他领域/完整发布门禁、既有auth与家庭前置异常延迟、20题先审/真实provider/自然人实测均未完成。后续发布仍须完整受管候选/SHA/备份/回退与既定重启限制。
