# A03第四工作单元：任务状态数据库版本比较与旧结果拒绝

时间依据：本轮心跳2026-10-31T15:29:06Z，北京时间2026-10-31 23:29；沿用前轮已归档的11-01文件名作链接，不改写旧证据。用户持续loop授权，先设计后实现。本轮只在隔离候选/测试库迁移，无生产库/配置/部署操作。

## 目标与兼容

目前DialogueStateStore每次UPSERT全量JSON，仅进程内账号锁，不阻止另一个进程保存新状态后本进程以旧结果覆盖。本单元增加独立的数据库revision（不是task.version），让真实增强聊天读写使用CAS；保留旧load/plain-dict save用于已有管理/夹具兼容，但它们写入也必须增加revision，使旧受保护快照失效。未将全部历史接口迁为强制CAS，不宣称完成多进程完整事务。

## 合同

1. dialogue_state新增`revision INTEGER NOT NULL DEFAULT 0`；新库直接创建，旧库仅在首次连接幂等补列，不重写state/updated_at。缺列迁移使用BEGIN IMMEDIATE后再次核对，避免双进程同补列；失败关闭连接。不会删除或回填用户任务。
2. 原load仍返回普通JSON字典；新load_for_update返回dict兼容StateSnapshot，版本/存在标志/账号/会话/数据库路径绑定在Python属性上，不进入JSON、prompt、历史或API。deepcopy保留独立版本，advance_state仍可使用原流程。
3. save(snapshot)在原有RunContext checkpoint/任务owner绑定后，以数据库revision条件UPDATE；不存在快照只INSERT ON CONFLICT DO NOTHING。成功commit后更新此快照revision；并发输家抛固定StateConflict，不覆盖最新state。其他调用者的普通save保留原行为但原子revision+1，避免绕过受保护快照的失效检测。重读不是自动重放业务/工具，冲突不得隐式重试。
4. snapshot拒跨账号、会话或数据库保存，即使没有task_envelope也不能转存；错误不输出身份、SQL、消息或路径。核心增强执行首次state读取改为load_for_update，后续复制和多次save均维持版本；只读helper继续load，不能重设原快照版本。
5. 普通聊天同步返回409 CONFLICT；异步job终态failed，error.code=CONFLICT，审计outcome=409；SSE已发HTTP200的场景用error事件表达CONFLICT，不再发done。公共提示固定“当前任务已被另一轮更新，本轮旧结果未覆盖任务。请查看最新方案后重试。”保持现有403账号归属处理。
6. 保护对象仅dialogue_state。它不能撤销此前已保存的确认画像/独立家庭draft计划或报告，不是跨库事务/持久化Run/命令幂等。真实增强入口冲突后不能再把这轮旧回复保存到STM或标为已完成；已发出的流式片段属于未完成预览，终态必须error。下一阶段以持久化Run/Artifact提交回执协调独立产物。

## 验证与回退

隔离测试旧schema迁移保原JSON与时间、重复/并发迁移、不同store/线程竞争只有一个获胜、缺失快照并发创建、legacy写使快照失效、scope拒绝、deepcopy和多次保存、元数据不进JSON；真实旅行增强入口受控模型阶段由另一store更新任务，最终旧结果被拒且STM无旧回复；HTTP/异步/SSE固定冲突格式。相关既有任务/旅行/画像/运行上下文组合在实际release白名单候选验收，所有外部模型/地图受控，无新真实请求。

本轮不发布。后续迁移随限定候选上线；旧代码SQLite读取忽略新增revision可运行，但旧写不会增加revision，因此回退必须整批撤销增强CAS读写接线，不能混跑新旧应用当仍受保护。不删除revision或生产state，不用备份覆盖新增消息。A03仍待持久化Run、命令幂等和跨产物提交；A01/A02/A11等按台账继续。
