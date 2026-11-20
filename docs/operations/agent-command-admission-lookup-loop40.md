# 第40轮实施：原请求编号覆盖接收空窗

日期：2026-11-04，Asia/Shanghai。依据：[先行设计](../design/agent-command-admission-lookup-loop40.md)。A03局部实现；设计、实现与局部累计验证完成；未独立审阅、未部署、未生产迁移。

## 行为与依据

已复现：页面原请求编号被保存，但真正command claim晚于排队与定位补充；第39轮有job接收回执，原编号查询仍返回None/HTTP404。新中立协议 `agent/job_admissions.py` 复用现有恢复入口：服务端计算的command_id/请求摘要同认证owner、job_id与接收记录原子落盘，无原请求/GPS/答案复制。无编号旧调用与旧库保持；关联写失败不入队。

恢复查询只在canonical command不存在时使用接收关联，使用原只读快照、最多2行检测歧义。唯一 accepted/running 为未取得完成回执的pending；真实进程退出才interrupted，复用固定中断摘要，saved_steps=0表示没有Run步骤，不推断业务完成。failed/cancelled如实返回；transport done不能充当canonical回答。多关联/悬挂/错owner/坏格式/坏阶段为unavailable，不猜测最新。已有command的原结果、指纹、取消/重放路径保持；本轮不提前claim、不改变重复准入语义。

现有网页恢复按钮已能消费pending/interrupted及失败状态，无新页面流程或自动重新执行。摘要查询只有格式/结构校验，没有原文不能重算，也不声称防数据库任意篡改。pending/held只证明未取得完成回执与进程持有权，不声称具体worker一定在运行。

## 验证进度

- 修前2反例均真实失败：已接收与排队取消关联在库，read_command_status仍返回None；不是缺接口或模拟测试本身失败。
- 实现后2项通过。新增27项及第39轮22项，共49/49通过；最终专项5.32秒。包括实际HTTP202/认证owner/客户端伪摘要忽略、server重算哈希、真实排队→开始→取消、提交失败/原子回滚、legacy库、歧义和坏关联、canonical优先、只读SQL授权拒写/无agent启动，以及两种真实进程退出后只凭原编号恢复。子进程先导入SDK再禁socket，均不调用真实provider。
- 累计候选从实际release68源（38新增）重建；原其他63产品与前80测试模块SHA、四个改动文件的限定AST核对通过。最终结果见下文；专项与累计不相加，不作为已发布或完整架构完成。

## 发布边界与后续

D1尚未收到明确同意；本轮不维护、停启、改计数或重复提问。固定域名/data-prod/8001/同名隧道、网络、生产源/manifest保持；没有生产schema/账户/资料改动、新真实模型地图请求或被阻断浏览器重试。

这里只读找回接收空窗状态。可执行队列payload/恢复、跨库交付、保留删除、重载后排队取消、依赖闭包与限定发布证据仍待。原请求正文不进sessionStorage或接收表，旧回执无关联不推测回填。11项与automation保持ACTIVE。

## 最终累计与证据

`python -X utf8 .dev-run/architecture-loop40/run_candidate.py` 在实际release重建的隔离候选运行81个限定模块：**2243项=2239通过、4既有跳过、99既有警告**，控制台372.13秒/XML 371.876秒。27新增与49专项均含在累计内；218个相关用例从最终XML提取，没有另算一轮。loop新增累计1378。基线2失败、初2通过、专项49及最终累计日志/XML均保留。

离线门禁8类39合同满足，11模型/10工具准入、65受控transport；release_eligible=false，不能由基础合同推导11项完成或真实推荐收益。执行协议与spec摘要保持，模型/Jev/阈值/检索排名未改。真实模型/地图新增请求0。

源/SHA/限定AST、前80模块与其他63产品保持、实际release/manifest及受保护配置/身份记录/计数核对完成。没有新的线上存活、长期稳定或独立审阅结论。复核脚本在`.dev-run/architecture-loop40/`：[结果](evidence/architecture-loop40/cycle40-result.json)、[证据清单](evidence/architecture-loop40/evidence-sha256.json)。归档限定源、当前设计/操作/逐项台账与协议、测试XML/日志/门禁/脚本；PROJECT_MEMORY只保存全SHA和已读当前摘录，不复制历史私密资料。
