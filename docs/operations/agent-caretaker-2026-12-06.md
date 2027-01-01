# Agent 问题管家实施与上线记录

日期：2026-12-06。对应[设计](../design/agent-caretaker-2026-12-06.md)。本记录只含聚合/合成证据，不复制真实对话、定位或密钥。

## 实际改动

- 新增 `src/observability/agent_caretaker.py`：每轮只读扫描近 7 天的持久 Run 首错步骤/中断、与终态 Run 关联的点踩 inbox、被审计的 5xx。按固定错误码和步骤归类，将来源指针 SHA-256、计数、活跃状态和时间写入私有 `agent_caretaker.db`。重复扫描幂等；撤回、重新提交、步骤归类变化、已解决后的新事件均有显式迁移。来源缺失/截断/失败为 `degraded`，超过 30 分钟无新扫描为 `stale`，只读状态不会建库。
- `src/scheduler.py` 启动即扫描，随后每 10 分钟一次；覆盖不全写 WARNING。`src/server/routers/system.py` 新增仅管理员可读 `/api/admin/agent-caretaker`，匿名 401、普通用户 403。工作区 `scripts/agent_caretaker.py` 提供 `status/scan/inspect/claim/resolve/dismiss`；`inspect` 只在本地临时给出最多 5 条 Run/反馈/审计 ID，API 和管家库不存原始 ID。
- 修复 `failure_miner.py` 助手兜底检测不可达、脱敏失败保留原文和写盘失败假成功；旧报告现在只包含固定信号/计数。一般评论单列 `comment_review`，不冒充负面点踩。发布后用新格式覆盖旧 `data-prod/logs/failure_report.json`。
- `resolve` 要求专属 operations 记录中的问题编号、验证状态、已上线状态、发布回执路径和 SHA-256，且回执与当前受管运行匹配；`dismiss` 要求固定原因。此门禁核对的是**证据绑定与发布状态**，不会自动审计测试内容，不能把某个现存 Markdown 当成修复证明。
- 创建本地 Codex 心跳“绿色智能体问题管家”，ID `01ff43be-7537-437f-b003-a301e6697597`，每 2 小时运行、状态 ACTIVE，绑定当前聊天。它读取结构化队列和脱敏聚合报告，复现后按项目先设计、独立验证、限定受管发布、操作留痕推进修复；无新问题保持安静，与现有架构心跳避免重叠。

## 验证与发布

| 验证 | 实际结果 |
|---|---|
| `.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/test_agent_caretaker_20261206.py tests/test_failure_miner_caretaker_20261206.py tests/test_scheduler_logging.py tests/test_admin_backend.py tests/test_agent_improvement_inbox_20261206.py tests/test_agent_experience_20261130.py tests/test_errors_health.py -q` | 89/89 通过；合成用例覆盖首错/无首错/中断、幂等、撤回/往返归类、时间上下界、缺源/截断/过期、敏感字段隔离、专属证据门禁和管理员权限。 |
| `py_compile` 六目标脚本/模块、`git diff --check` | 通过。 |
| 首次 `publish_agent_caretaker.py preflight` | 受公网 `/api/ready` 一次 15 秒超时阻断，未安装；本地 200/公网重试 200 后再次 preflight 通过。 |
| `publish_agent_caretaker.py build/preflight/apply` | 最终 v3 候选从活动 release 849 文件构建为 850 文件；四目标 SHA 冻结，846 非目标 SHA 不变。18 库私有备份、回退启动 0；受管 run 从 `d03721054582457cbe734ad0e3e230e6` 到 `626e5403ad0d4d80906ad126fe9bfd82`。回执：`.dev-run/agent-caretaker-v3-20261206/publication.json`，状态 `published`。 |
| 上线后状态与公网 | 首次管家扫描 `2026-12-06 12:03:11 UTC`，runs/feedback/audit 均 `ok`、coverage `complete`、结构化队列 0；`/api/admin/agent-caretaker` 匿名 401；本地 ready 200。公网 ready 首次 15 秒超时，复测 200（2.49 秒）。 |
| 旧报告隐私更新 | 执行 `DATA_DIR=data-prod python scripts/mine_failures.py --hours 5`，新报告只含类别、固定摘要和计数；当时有 1 条 `unquantified_carbon` 高优先级质量信号。尚无样本级复现，未归因、未自动关闭。 |
| 自动化调度 | 通过 Codex 自动化工具创建并更新；配置文件核验 ACTIVE、`RRULE:FREQ=HOURLY;INTERVAL=2`、当前聊天绑定，提示同时检查结构化队列与安全聚合报告。首个未来触发结果尚未观测。 |

四个发布目标 SHA：`agent_caretaker.py` `433cf5c3b0d9abcfaea899743078f06e6e0ace03eb8564b328aa261539696a51`；`failure_miner.py` `e5c32b49ae037515d6b41da5b298f840ba6e2593720d2e62595e64e53770f717`；`scheduler.py` `6a2c7e99a72b688faaec89d2f8d4ff0dd2d9dbb23747339342c97ed5c099c828`；`system.py` `a3dc65ce6fb78fdddd89c178a3c05685236ff3d880aab93df700bf202069e475`。均与活动 release 字节 SHA 匹配。初版和 v2 候选未发布，保留在 `.dev-run/` 供审查。

## 状态、限制与下一步

**已实现并上线**结构化巡检、去重队列、管理员状态、旧报告隐私修复；**已配置**两小时本地修复心跳。首次线上扫描证明采集可运行，尚不能证明长期稳定、真实缺陷修复率或 Agent/Skill RSI 提升。现有 1 条匿名质量信号需后续独立复现；不能仅凭关键词判定为真实错误。管家当前不自动运行不可信代码，也不自动激活 Prompt/Skill/经验；独立留出不足时保持候选关闭。当前 5xx 只覆盖有审计的端点，异常 Run/点踩之外的质量信号靠旧挖掘器的聚合报告；服务停止时进程内巡检也停止，外部监督器负责进程存活，本地 Codex 心跳受该设备可运行条件限制。

回退：`python scripts/publish_agent_caretaker.py rollback`，仅在回执与当前运行身份匹配时执行；恢复四个服务目标和 manifest，保留私有管家库供复核。自动化可按用户指令暂停；本次未执行回退。

## 例行巡检：2026-12-07 04:13（Asia/Shanghai）

- 执行 `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0；最近扫描为 2026-12-06 20:11:17 UTC。
- 读取 `data-prod/logs/failure_report.json` 的固定类别与计数：沿用 02:17 生成的 12 小时窗口报告，1 条低优先级 `carbon_intake_clarification`，未见新类别；该报告非新一轮挖掘。
- 执行 `.venv\Scripts\python.exe scripts\public_server.py status` 和官网 `/api/ready` 探针：活动运行仍为 `3ba3431bc8954cecbc9c3cf52a512805`，受管状态 `running`、本地 ready、server/tunnel 重启计数均 0，官网 HTTP 200。v3 发布回执仍为 `published`，无新发布或回退。
- 本轮仅只读检查并更新文档；无代码、数据或服务配置修改，因此未重复运行回归测试。下一轮继续按两小时心跳检查；此前隧道间歇波动仍需持续观察，单次 200 不证明长期稳定。

## 例行巡检：2026-12-07 06:11（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-06 22:11:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- `data-prod/logs/failure_report.json` 已由调度器在 05:23 生成新的 5 小时窗口：会话、反馈、服务错误与固定信号计数均 0。先前 12 小时窗口内的低优先级澄清已不在新时间窗，不能据此认定用户问题已修复。
- `.venv\Scripts\python.exe scripts\public_server.py status`：仍为发布运行 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 1.67 秒）。未更改服务、代码、数据或自动化配置，未触发回退；只读检查无需重复回归测试。
- 下一轮继续查三源覆盖和新固定信号；公网探针单次成功仍不能证明隧道长期稳定。

## 例行巡检：2026-12-07 08:11（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 00:01:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 安全聚合报告仍为 05:23 生成的 5 小时窗口，来源计数和固定信号均 0；未运行新的挖掘，不把时间窗内零计数当作缺陷修复证明。
- `.venv\Scripts\python.exe scripts\public_server.py status`：活动运行 `3ba3431bc8954cecbc9c3cf52a512805`，受管状态 `running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 1.49 秒）。本轮只读检查并更新文档，无代码、数据、配置或部署改动，无需重复回归测试；继续例行监测。

## 例行巡检：2026-12-07 10:16（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 02:11:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 安全聚合报告仍为 05:23 的 5 小时窗口，来源和固定信号计数均 0；该窗口可能排除了旧事件，不能推断真实答复质量提升。
- `.venv\Scripts\python.exe scripts\public_server.py status`：受管运行仍为 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 1.85 秒）。本轮仅检查并写文档，无代码、数据、配置、部署或回退操作，未重复回归测试；下一轮继续观察新信号和隧道稳定性。

## 例行巡检：2026-12-07 12:13（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 04:11:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 调度器 10:23 生成新的安全聚合 5 小时报告：会话、反馈、服务错误、固定信号计数均 0；不将此时间窗的零计数解释为质量提升。
- `.venv\Scripts\python.exe scripts\public_server.py status`：仍为 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 4.24 秒）。仅完成只读巡检与文档更新，无代码、数据、配置、部署或回退，未重复回归测试；继续检查来源覆盖及公网波动。

## 例行巡检：2026-12-07 14:13（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 06:11:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 安全聚合报告仍为 10:23 的 5 小时窗口，来源及固定信号计数均 0；这不是对旧问题已解决的证明。
- `.venv\Scripts\python.exe scripts\public_server.py status`：活动运行 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 2.98 秒）。本轮仅只读检查和文档更新，无代码、数据、配置、部署或回退，未重复回归测试；下一轮继续常规监测。

## 例行巡检：2026-12-07 16:19（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 08:11:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 调度器 15:23 生成的 5 小时安全聚合报告显示 2 个会话、反馈 0、服务错误 0、固定质量信号 0；仅核固定类别和计数，未查看或复制原文。零信号不等于全部答复正确。
- `.venv\Scripts\python.exe scripts\public_server.py status`：仍运行 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 2.90 秒）。本轮只读检查并更新文档，无代码、数据、配置、部署或回退，未重复回归测试；继续例行监测。

## 例行巡检：2026-12-07 18:17（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 10:11:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 安全聚合报告仍为 15:23 生成的 5 小时窗口，2 会话、反馈与服务错误各 0、固定质量信号 0；不将零信号推断为全部答复正确。
- `.venv\Scripts\python.exe scripts\public_server.py status`：活动运行 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 2.32 秒）。本轮只读检查并更新文档，无代码、数据、配置、部署或回退，未重复回归测试；下一轮继续监测。

## 例行巡检：2026-12-07 20:21（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 2026-12-07 12:21:17 UTC，覆盖 `complete`，runs/feedback/audit 均 `ok`，待办 0。
- 安全聚合报告仍为 15:23 的 5 小时窗口，2 会话、固定信号 0；未查看原始对话，零信号不证明全部回答正确。
- `.venv\Scripts\python.exe scripts\public_server.py status`：仍为 `3ba3431bc8954cecbc9c3cf52a512805`，`running`、本地 ready、server/tunnel 重启计数 0；官网 `/api/ready` HTTP 200（约 2.50 秒）。本轮只读检查并更新文档，无代码、数据、配置、部署或回退，未重复回归测试；下一轮继续检查新报告及待办。

## 质量信号处理：2026-12-07 22:17–22:49（Asia/Shanghai）

20:23 调度报告新增 1 条中优先级问因信号；结构化队列仍 0、三源完整。按[专属设计](../design/agent-caretaker-frustration-question-2026-12-07.md)完成脱敏特征复核、合成反例、检测器分级和时间窗修正，并按[专属实施与受管发布记录](agent-caretaker-frustration-question-2026-12-07.md)限定单文件上线。当前 run `575cf5cf95544a0cacb47529dbeaba18`，发布回执 `published`，112/112 相关回归通过；12 小时报告保留 1 条低优先级 `why_behavior_review` 待复核。匿名信号未映射到结构化问题编号，不执行队列 `resolve`；信号重分级不证明真实 Agent 质量提升。

## 例行巡检与新反馈：2026-12-08 21:45（Asia/Shanghai）

- `.venv\Scripts\python.exe scripts\agent_caretaker.py status --data-dir data-prod`：最近扫描 21:39，coverage `complete`，runs/feedback/audit 三源 `ok`；新增两个高优先级 `open` 点踩分组（各 1、2 个事件），不标记为已修复。`inspect` 两组共定位 3 个反馈与对应 Run，均在同一会话；反馈原因结构分别涉及答复不准确、重复提问和缺少可操作入口，最后观察步骤分别为 `done`、`plan`，**不是首错**。其中一个 Run 为 `partial`、有工具步骤 `partial`；另两个为 `waiting_user`，其中一个意图步骤 `error`。私有会话只作结构检查，未在本记录写入原话、地点或身份。
- 20:23 生成的 5 小时安全聚合报告：6 会话、4 反馈、服务错误 0；固定信号计数为 `negative_feedback=3`（高）、`comment_review=1`（中）、`unquantified_carbon=3`（高）、`carbon_intake_clarification=1`（低）、`assistant_fallback=3`（中）。未量化碳排及兜底属于匿名启发式信号，尚不能认定与以上点踩同根或确定首错。
- `.venv\Scripts\python.exe scripts\public_server.py status`：活动 run `b45bb49b87254c7a93f9263a99c20af0`，`running`、本地 ready、server 重启 0、tunnel 历史恢复 3 次；官网 `/api/ready` HTTP 200。此前手机报告修复仍在当前 release。
- 本轮只读核查、追加操作记录和索引；没有执行业务代码/配置/生产数据修改、测试、发布或回退。架构改造仍处活动阶段，按管家计划避免同时改同一 Agent 链路；两组工单保持 `open` 待定点复现与先行设计，尤其需要核对多轮行程确认与路线入口的实际状态。下一轮先复核新反馈是否继续出现，再按独立设计、隔离回归和受管发布推进；不能据点踩或启发式信号直接宣称首错。
