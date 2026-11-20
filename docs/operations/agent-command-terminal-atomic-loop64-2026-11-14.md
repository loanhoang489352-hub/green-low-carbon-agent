# 第64轮 Run与命令同库终态原子封存：实施记录

日期2026-11-14。对应[设计](../design/agent-command-terminal-atomic-loop64-2026-11-14.md)。已设计、已实现、已隔离验证；未部署、release_eligible=false。主会话负责总台账及限定候选整合。

## 实际改动

- `commands.stage_current_command_result`从STM持久回执取得校验SHA并暂存最小封存绑定；`current_command_completion`核对当前claim、库路径、user/cid/run及token。没有stage不能封存成功。
- `RunContext.finish_journal`仅在正常done/partial/waiting_user且当前有command时传入封存绑定；无command/失败/取消走原合同。最终commit前重新检查合作预算与本地取消。
- `RunJournal.finish`在同一BEGIN IMMEDIATE内核owner_epoch、user/cid/run、claim_token、request_hash、result_hash、claimed状态，Run与command一起更新。持久取消在事务内检查，第二写/commit前异常回滚二者。无新DDL。
- 外层`CommandLedger.complete`对已一致状态与SHA只读返回，避免重复更改updated_at；legacy claimed回执修复及冷只读继续兼容。
- 新20项正常/边界/异常测试；旧loop8/9两场景加显式合成SQL形成旧done/claimed数据，原恢复断言完整保留。未改core或并行其他产品文件。

## 证据与验证

`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop64/run.py before5`子进程使用独立before-project/src的三源旧副本，新增真实chat丢后置complete用例实际得到Run=done、command=claimed，断言失败。记录该真正行为反例，不以API缺失TypeError充作功能复现。来源绑定、XML与167次合成SQLite连接审计均保存，外网/越界0。父打印因GBK编码失败，但子pytest原始日志/XML/审计有效。

`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop64/run.py final3`最终171项全过，0失败/错误/跳过，35.21秒，2既有utcnow弃用警告。包括20新、loop57同库STM回执、loop8/9首答重放与冷读、loop5 Run、loop58中断保存（38项）及loop49等待（27项）。SQLite触发器证明第二写失败时Run不单独成功；本地取消/持久取消/预算、owner/请求/claim/hash等不匹配均关闭成功路径；真实增强聊天丢失外层hook后两项已一致封存。新触发器禁止重复UPDATE仍允许外层complete验证返回。

审计及源SHA见[结果](evidence/architecture-loop64/result.json)、[最终边界](evidence/architecture-loop64/final3-boundary.json)、[SHA](evidence/architecture-loop64/sha256.json)。没有模型或地图真实请求、生产SQLite读取、服务控制、迁移及发布。

## 初次失败与排除

首API测试1红仅表明缺新增入参；首次相关99过2旧场景预期失败，已按设计改明确legacy夹具。before首次缺chat fixture；before2/3因测试模块插入root/src而未实际用旧源，其中before3末尾源码绑定断言揭穿，该两次不能作有效旧版成绩。改独立project复制后，before4被不可访问的tests/.artifacts挡在测试前，明确排除该非源目录后before5真实红。final首次142过27错误因LOOP49_EXPECTED_ROOT未设，不是产品错误；补测试环境后169全过，再加2事务/重复写合同最终171全过。原日志保存在.dev-run/architecture-loop64，未覆写为通过。

## 局限与下一步

这只原子化dialogue_state库中的Run与command正常终态。STM另库已提交、终态事务尚未提交时仍可中断，保留第58轮saved_response/completion_verified=false，不从正文自动补done，不自动重做工具。取消为合作式且以最终事务序列化点为界，未强杀线程。没有解决完整Run/job跨库保留、队列恢复、独立任务质量、真实服务与自然人效果。

前副本在.dev-run/architecture-loop64/before；回退只能按完整协议依赖与停写门禁审查，不能恢复不理解Run表的旧执行器。下一步将此三源及两legacy夹具/20新测试交主会话，在当前release限定依赖候选中集成后再决定发布；本轮不单文件上线。
