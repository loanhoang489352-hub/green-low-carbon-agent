# Agent 管家问因信号分级与时间窗修正：实施、验证、上线

日期：2026-12-07（Asia/Shanghai）。对应[设计](../design/agent-caretaker-frustration-question-2026-12-07.md)。状态：**检测器已实现、已验证、已受管上线**；没有据此认定真实 Agent 答复正确或错误。本记录只含固定类别、计数和脱敏特征，不含真实对话、身份、位置或密钥。

## 发现与归因边界

20:23 的 5 小时安全报告从 1 个会话中报出 1 条中优先级 `user_frustration`；结构化管家三源 `ok`、待办 0。私有源只读特征显示对应用户消息约 12 字，只命中通用问因词，后续有约 377 字助手回复。关键词本身不能证明用户抱怨或 Agent 出错。源码确认旧规则把任意“为什么”归为挫败；另有会话按最近活动筛选、整段历史消息参与挖掘的重复计数风险。这次消息在当时报告窗口内，不能把它说成历史重放问题。

## 实际改动与反例迭代

- `src/observability/failure_miner.py`：明确失败词或“为什么+遗漏表达+产品动作”保持中优先级；提及报告、行程、路线等产品结果但缺明确失败语义的问因记固定低优先级 `why_behavior_review`；普通知识问因不触发。报告仍只输出闭集类别、固定摘要与计数。
- 读取会话消息时过滤时间戳早于窗口或超过本机当前时间 5 分钟的消息；带时区及 UTC `Z` 先转本机时间再比较；无/坏时间戳保留兼容。没有更改 SQLite 模式或生产原始对话。
- 合成新反例先在旧实现上失败：2 条中性问因被错误计中优先级，旧消息随活跃会话重计。首个仅删除问因词的候选又被独立审查构造的 3 条问因纠错句证明会漏报，未发布；补中/低/无信号三档后，发现单字“未”会把“未来报告”误算为遗漏，补设计、测试并改成具体短语。以上未成熟候选均未发布。
- 最终 `.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider tests/test_failure_miner_caretaker_20261206.py tests/test_agent_caretaker_20261206.py tests/test_scheduler_logging.py tests/test_admin_backend.py tests/test_agent_improvement_inbox_20261206.py tests/test_agent_experience_20261130.py tests/test_errors_health.py -q`：**112/112 通过，退出码 0**。独立只读复核对分级/时间窗 12/12 通过，无新的明确发布阻断。`py_compile` 与目标 `git diff --check` 通过。
- 发布前仅只读用新代码对生产 12 小时窗口验证固定计数：2 会话、低优先级 `why_behavior_review` 1、其他信号 0；原 20:23 报告为中优先级 `user_frustration` 1。这里只证明检测器分类按预期变化。

## 受管发布与线上核验

- 新建限定发布脚本 `scripts/publish_caretaker_frustration_question.py`，从活动 run `3ba3431bc8954cecbc9c3cf52a512805` 的 850 文件 release 构建单文件候选；850/850 文件，**849 非目标 SHA 不变**。目标 `failure_miner.py` SHA256 `0ecf4a29c8d0333be75af87cac96f8e5ed4f08cac5ad3eea7cdca76f6592c12e`。
- 官网 `/api/ready` 连续 3 次 200 后，`preflight` 返回 `preflight_passed`，`apply` 回执 `published`：新 run `575cf5cf95544a0cacb47529dbeaba18`，19 个私有数据库备份，回滚启动 0。回执在 `.dev-run/caretaker-frustration-question-v1-20261207/publication.json`，生产 release 目标 SHA 与回执一致。
- 发布后受管状态 `running`、本地 ready HTTP 200、官网 ready HTTP 200，匿名管理端点 `/api/admin/agent-caretaker` 为 401，管家 runs/feedback/audit 均 `ok`、覆盖 `complete`、待办 0。切换期间隧道因 `no_ready_connections` 自动恢复 1 次，server 重启 0；随后 3 次官网 ready 均 200（约 0.95/2.11/6.75 秒）。这不证明公网长期稳定。
- 用 `DATA_DIR=data-prod` 执行 `scripts/mine_failures.py --hours 12` 重算安全白名单报告：2 会话、`why_behavior_review` 低优先级 1、中优先级 `user_frustration` 0，未复制原文。下一轮正常调度会恢复 5 小时窗口。
- 更新现有两小时一次的“绿色智能体问题管家”心跳 `01ff43be-7537-437f-b003-a301e6697597`：提示明确 v3 与本次 v1 均已发布、勿重复 apply，并指向两份操作记录；状态仍为 `ACTIVE`，原周期与目标聊天不变。

## 回退、限制与下一步

回退入口为 `.venv\Scripts\python.exe scripts\publish_caretaker_frustration_question.py rollback`，仅在回执与当前运行身份匹配时使用；本轮未回退。匿名信号没有结构化队列问题编号，不执行 `resolve`。无/坏时间戳仍可能让旧消息重计；词表启发式仍可漏检未列入的真实抱怨，低优先级问因也可能只是正常问题。没有独立标注的自然任务，不能宣称误报率、召回率或真实用户体验改善。下一轮继续监测固定信号、结构化队列与公网稳定性；持续网络故障另行设计和诊断，不与本次分类修复混发。
