# Loop 57：对话归档与命令回执同事务设计

日期：2026-11-10。状态：已实现并本地验证，未部署；实际结果见[实施记录](../operations/agent-command-archive-atomic-result-loop57.md)。

## 依据与范围

Loop55/56 已使长历史回执写入与只读读取遵守同一归档容量、所有者和消息结构合同，但现有增强聊天先提交 user/assistant 消息，再由 `scoped_agent_run` 调用 `stage_current_command_result` 进行第二次 STM 更新。若进程在这两次提交之间退出，回答已经可见，回执却缺失，命令因安全策略不会重复执行，用户无法通过同一 command id 取回已保存结果。

本轮只缩小这个同一 STM 数据库内的提交窗口：在 core 保存最终 assistant 消息时，将绑定当前 claim/run 的稳定结果对象一并放入 assistant metadata，使内容与回执由 `ShortTermMemory.add_messages` 的同一事务提交。现有事后 stage 调用保留为幂等兼容核验/旧入口补齐；它必须接受完全相同的已存对象，对冲突对象仍拒绝。

不修改 run journal 状态机、命令claim、结果schema版本、用户可见回答、响应字段、预算、重试、领域计划、STM schema、完整JSON归档、TTL或16MiB容量。不给跨数据库 SQLite 事务背书；Run journal 与 STM 仍是两个库，进程退出与真正 worker 终止边界仍遵守既有合同。

## 实施约束

1. 只在受管 `chat_enhanced` 已有当前 Run 和 command claim 时准备对象；非命令对话 metadata 完全不变。
2. 结果 payload 保留既有重放要求中的最终 `trace`。core 在保存前构造成功路径的最终轨迹快照，但暂不发布刚结束的保存/终态两步；包含回执的消息事务成功后再发布这两步。若事务失败，改为失败保存步骤及失败终态后再发布，事务中不存在可重放回执。payload 移除 `run`/`command` 局部字段，并把 conversation commit 固定投影为成功保存。
3. 回执marker必须精确绑定 command id、claim token、run id，payload conversation id 与 assistant content 一致，canonical SHA256 和 2MiB结果上限保持；超限/不可序列化不得保存不完整回执。
4. 后置stage若发现相同回执只验证幂等成功，不做第二次数据修改；若不同则失败关闭。旧消息中无回执的兼容读取/补齐路径保留。
5. 保持 `read_command_result` owner只读、16MiB全归档边界及错误对客户端静默。

## 验收

- 修前精确反例：同一轮先写消息、后写回执，模拟第二步前退出，归档可见消息但查询不到回执。
- 修后：消息和回执同一 `add_messages` 调用/事务出现；在“后置stage”前模拟退出仍可按marker读到已验证产物。
- 重放同一对象幂等成功且归档字节/版本不变；同marker不同结果冲突，不覆盖首次结果。
- DB写事务回滚时消息与回执都不可见；异账号、错误marker、坏SHA、超结果容量不泄漏或误报。
- 首答与重放的公开 trace 完全相同；尚未提交前不先向流式监听者发布保存成功。
- 旧数据/兼容补齐场景：若消息事务中没有内嵌回执，事后补齐失败仍不能让命令发布完成；主路径已原子写入时，单独故障注入 `attach_command_result` 不再代表有效失败边界。
- 运行直接模块合同、loop56活跃回执/故障、命令回执与历史回归测试；记录完整通过、失败、跳过及依赖限制。

## 发布与回退

本轮只允许本地实现和隔离SQLite验收，不执行受管服务、生产数据/DB访问、外部模型/地图请求或部署。若未来发布，必须另核完整实际release依赖、候选SHA、备份、回退与当前受管授权；本设计不作为新维护或重启授权。
