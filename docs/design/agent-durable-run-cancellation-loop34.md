# 持久化显式Run取消请求（loop34）

2026-11-03。依据四入口及loop33最终63源候选，选择A03独立切片：重启/失去内存job入口后，用户可按持久化owner/cid/run_id发出取消意图，后续合作式边界阻止迟到成功写入。动态地图当前等待安全浏览器上下文，不在本轮尝试绕过。

## 合同与范围

新增最小 `agent_run_cancellations` 表（run_id唯一、user_id、conversation_id、requested_at），由正常RunJournal初始化幂等创建。只存服务端归属与取消意图，无原对话/原因自由文/位置/凭据。旧schema冷接口不迁移；无表时请求返回固定不可用，检查函数兼容未写新意图的旧库。

新增纯文件路径限定的取消模块及冷HTTP适配器；注册 exact POST `/api/agent/run/cancel`，登录身份先于严格body，仅允许conversation_id/run_id。固定任务库mode=rw，不创建数据库/agent/账户/记忆，不执行工具或回放。单BEGIN IMMEDIATE先核canonical Run owner/cid；未知/foreign统一404，running时幂等写意图，终态仅返回not_running且不新增记录。返回requested不称底层SDK停止；ack依据Run终态cancelled，其他终态保持原结果，不回滚已存产物。

RunContext已绑定journal后，在原checkpoint读取同scope意图；发现则设原event、mark_cancelled并抛原JobCancelled，复用原取消终态和命令失败路径。journal写入边界用当前conn核意图，拒新step/观测/state/public snapshot；成功终结done/partial用同写事务核意图，避免请求先提交却仍发布成功。取消终态及失败终态保原单赢家逻辑；异常不伪装成完成。无本轮绑定journal的旧纯本地context保兼容，不另建取消源。

明确限制：这是持久化意图与合作式阻止迟到提交，不强杀SDK/线程、不将running立即标cancelled，不覆盖所有后台或未绑定journal引擎；当前等待循环直到下一个已有checkpoint才感知。本轮提供API，不改变现有job按钮或假称前端已接入。已提交state/观测/STM/其他库不删除，跨库原子交付和通用自动恢复仍待。

## 验证、候选与回退

先冻结受改3来源（run_context/run_journal/chat路由）与loop33对比，保存缺接口/无持久化取消的反例。隔离合成DB和受控transport，验证owner/cid/重复/终态/旧schema、不创建冷库、严格body/null/未知字段、跨连接/进程请求、checkpoint/step/state/观察/final/finish拒迟到、失败/取消不伪杀、正常无意图兼容及真实registered route鉴权合同。必要本机HTTP按正常审批，不新真实服务。

以实际release创建显式65源限定候选，保留其他dirty工作和原因子/检索/Jev/模型参数；专项与相关旧取消/幂等/观测/final测试后跑原基础合同门禁。不因测试数宣称自然人质量或已部署。

回退仅本轮3改2新和新路由；旧代码忽略新表，保意图及历史，不删除用户状态。生产迁移/部署/重启均不在本轮验证中执行；未来限定发布需SHA/备份/回退/受管机制和完整门禁，原域名/data-prod/8001/隧道网络保持。

实现后32项专项中31过、1项严格body反例失败：bool run_id虽被底层拒绝，但适配器先求值state_path，违反无效请求在接触存储入口前完成校验的合同。保留失败与当时来源，适配器复用纯scope校验后才解析固定路径；不放宽原断言或允许bool ID。
