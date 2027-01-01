# Agent 管家低碳澄清信号修正：候选验证、阻断与受管发布

日期：2026-12-07（Asia/Shanghai）。对应[设计](../design/agent-caretaker-carbon-clarification-2026-12-07.md)。状态：**已实现、已本地验证、已受管部署并完成公网核验**。本记录只保存结构化/脱敏统计，不保存真实用户对话、位置或密钥。

## 观察与首错

已上线的管家结构化队列三源持续 `ok`、当前无待处理项；旧失败报告仍有 1 条高优先级 `unquantified_carbon`。对私有短期记录只读提取特征：相关用户消息约 19 字，无显式量化问题或已给距离；下条助手回复约 142 字，索要距离而无行动建议。检测器把本该继续收集输入的回合直接算作“量化答复缺失”，这是**信号分级误报候选**，未证明 Agent 本身回答正确或自然人效果良好。

首个候选 v1 用规则跳过该回合；独立复核造出已有城市、询问减排量、已有交通建议三个漏报反例。v2 补了这些句式，但第二次复核又发现“去某地”“几公斤”“更适合”等同义表达漏报。两个候选都未发布。v3 将明确缺槽澄清记为固定低优先级 `carbon_intake_clarification`，其余缺量化答复仍记高优先级 `unquantified_carbon`；不再静默删除观测。两种信号都只落类别与计数，不含原文。

## 实际修改与验证

- 仅行为文件 `src/observability/failure_miner.py`：增加澄清分级，保持数字单位/未量化声明及报告字段白名单；测试文件补合成澄清、明确数量、跨城目的地、实质建议和同义反例。另建受管单文件发布脚本 `scripts/publish_caretaker_carbon_clarification.py`。
- `python -B -m pytest -p no:cacheprovider tests/test_failure_miner_caretaker_20261206.py tests/test_agent_caretaker_20261206.py tests/test_scheduler_logging.py tests/test_agent_improvement_inbox_20261206.py tests/test_agent_experience_20261130.py -q`：**62/62 通过**。`py_compile` 及 `git diff --check` 通过。两次独立只读复核 v3 未见新上线阻断，但提醒 high/low 都是启发式，缺标注集。
- 发布前对生产数据仅只读运行 `mine_failures(hours=12)`：3 个近期会话中的 1 个低碳回合被 v3 归为低优先级澄清；这是分类对照，不能作为真实 Agent 质量收益。当时 `data-prod/logs/failure_report.json` 仍由旧 release 生成，尚未改写为新分类。
- v3 限定候选 `.dev-run/caretaker-carbon-clarification-v3-20261207/candidate` 基于活动 850 文件 release 构建，仍为 850 文件，**849 非目标 SHA 不变**。`preflight` 一度通过，原运行身份 `626e5403ad0d4d80906ad126fe9bfd82`。

## 首次发布阻断

首次 `apply` 在安装前重复 preflight 时因公网 `/api/ready` 连接超时被硬门禁挡下；**没有停服、没有备份、没有替换目标文件、没有回滚**。本地 ready 200、受管进程仍 `running` 且运行 ID 未变。公网探针一度连续 200、随后再超时（3 次验证 200/200/000）；隧道日志显示 QUIC 连接无近期网络活动、连接重试和一次本地 DNS 查询超时。当时未跳过门禁，回执文件不存在，不能称为上线。

首次阻断后未跳过门禁；保持同一 v3 候选等待下一轮公网稳定。

## 受管发布与线上核验（2026-12-07 02:09–02:18）

- 复核活动运行 `626e5403ad0d4d80906ad126fe9bfd82` 仍为 `running`，本地 ready 为真，管家三源覆盖 `complete`、队列 0。官网 `/api/ready` 先后 4 次为 200，其中 3 次间隔约 5 秒；随后 `scripts/publish_caretaker_carbon_clarification.py preflight` 返回 `preflight_passed`，850/850 文件。
- 对同一候选执行 `scripts/publish_caretaker_carbon_clarification.py apply` 成功，回执 `published`，新运行 `3ba3431bc8954cecbc9c3cf52a512805`。850/850 文件，849 个非目标 SHA 未变，受管脚本备份 19 个私有数据库，回滚启动 0。生产 release 的 `src/observability/failure_miner.py` SHA256 为 `d5d80a5836db964a9d2f1edc40eedff1d9577aa025204cc923c385f027d59816`，与回执目标一致。
- 发布后受管服务 `running`，supervisor、应用、隧道进程存活，server/tunnel 重启计数均 0；本地与官网 `/api/ready` 均 200。官网未授权访问实际管理端点 `/api/admin/agent-caretaker` 返回 401。生产 CLI 再查管家三源均 `ok`、覆盖 `complete`、待办 0。
- 用 `DATA_DIR=data-prod` 运行 `scripts/mine_failures.py --hours 12`，安全白名单报告统计 1 个会话、1 个固定低优先级 `carbon_intake_clarification`，高优先级 `unquantified_carbon` 为 0。该变化只证明检测器按规则重新分级，不证明实际答复或长期用户体验改善。
- 将现有两小时一次的“绿色智能体问题管家”心跳 `01ff43be-7537-437f-b003-a301e6697597` 的提示更新为“v3 已发布，勿重复 apply，继续观察信号”；自动化仍为 `ACTIVE`，原周期与目标聊天不变。

回退入口为 `python scripts/publish_caretaker_carbon_clarification.py rollback`，仅在回执与当前运行匹配时使用。公网此前有 QUIC/DNS 间歇超时，单次成功发布不代表网络长期稳定；后续继续由管家监测，若再出现持续网络故障另立项诊断隧道，不混入本次分类修复。

限制：没有独立标注的自然任务集，无法测误报/漏报率；现有匿名报告不能精确追到首错步骤。本轮只修监测分类，不涉及 Agent/Skill RSI 经验激活或模型参数。
