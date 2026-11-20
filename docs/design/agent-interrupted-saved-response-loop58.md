# Loop 58：中断命令的已保存回答只读恢复

日期：2026-11-11。状态：已实现并隔离验证，未部署；见[实施记录](../operations/agent-interrupted-saved-response-loop58.md)。

## 问题与依据

承接 A03 和 loop57：STM 已在同一事务保存 assistant 正文与命令回执，但 Run Journal 在另一个数据库。若进程在 STM 提交之后、Run 终态提交之前退出，`read_command_status` 提前返回 interrupted，已保存回答不能通过当前恢复入口展示。回执只能证明正文已保存，不能证明后续取消检查、预算检查或 Run 完成写入成功。

只读调查依据：`src/agent/commands.py` 的 interrupted 提前返回和终态归档校验，`src/agent/run_context.py` 的退出检查，`web/index.html` 的 recoverLastCommand。既有基线与 loop57 实施记录保持。实际 release 尚缺完整命令协议依赖，本轮不把单文件补丁当作可部署候选。

## 行为与数据合同

1. 保持状态 interrupted，不写 Run/command，不自动重放或补完成。已归档 interrupted，以及 running/claimed 且现有 owner_state 能证明退出，两种路径可以尝试找回。Run 与 command 的非空 owner_epoch 必须完全相同；live/unknown、失败、取消、冲突或 epoch 不匹配均不附加正文。
2. 抽出既有只读归档校验，终态路径复用，维持 owner 隔离、唯一三字段 marker、SHA256、正文一致性、2MiB结果/16MiB归档、TEXT/对象结构和只读连接约束。不改任何阈值、排序、模型或数据库 schema。
3. 中断响应新增 `saved_response: {message, conversation_id}` 和 `completion_verified: false`。仅投影已核验的非空字符串正文，不返回 result、trace、计划动作、工具对象或完成元数据。失配/缺失回执只保留原中断响应；数据库故障、超限或不可解析归档仍用固定 CommandUnavailable，不暴露原始错误。
4. 前端仅在 interrupted、completion_verified 严格为 false、会话编号相同且正文为非空字符串时，用 textContent 显示“已保存的回答（执行未确认完成）”。显示在恢复提示区，保留中断/需明确新请求的提示。重复查看替换同一区域，不追加重复聊天，不 settle 命令，不自动打开历史、重试请求或启用旧方案动作。
5. 身份切换或开始新请求时，现有恢复区域清理也清掉正文；等待 GET 返回时仍核对 identityEpoch 与当前命令，旧身份结果不能显示。

## 验收与实验边界

- 正常：已归档中断、确证退出但未归档、100/1000轮后早期回执；重复 GET 与冷进程均能读取正确正文，无写入。
- 边界：claimed/interrupted组合、空 epoch/不匹配、live/unknown、失败/取消/冲突、缺库/缺回执、其他账号、重复 marker、错误 SHA/正文、容量上限、不可解析对象。
- 前端：正文可见且保持未完成提示；HTML作为纯文本；重复查看不重复正文；严格校验标志与会话、身份竞态、无额外业务 POST/settle/计划动作；旧 interrupted 无回执显示保持。
- 回归：现有归档读取、活跃回执、原子保存、幂等/命令恢复合同，必要 UI 合同。仅隔离合成 SQLite/账号；测试阻断外网，模型/地图请求预算均为0。不读取生产对话或定位。
- 冻结改前源与实际 release 保护 SHA；记录修前失败、修后通过、任何真实失败/跳过。不能把合成合同测试称为真实用户收益。

## 发布与回退

### 验收发现后的限定修订

真实 Edge 合成页面在390px已通过，1440px时现有悬浮宠物拦截恢复按钮点击，30秒超时。恢复区继承 space-between 把按钮推至右侧悬浮区域。本轮只把该恢复区改为 flex-start 并允许换行，使查看按钮紧跟提示排列；不改宠物组件及其他状态区。补充“响应已收到但 JSON 延迟，身份切换后释放”的确定性验收，单独覆盖第二次身份检查。

本轮只实现 commands 读路径与恢复提示 UI，保留其他 dirty 工作。实际 release 缺完整 Run/command 协议；待完整限定候选及端到端依赖验收后再按既有授权发布。此次不加载应用、不重启监督器/隧道、不改配置/数据。回退仅恢复本轮冻结的两个目标文件的本轮改动；不回滚其他工作。最终 operations、PROJECT_MEMORY 与逐项台账分别记录设计、实现、验证、部署状态。
