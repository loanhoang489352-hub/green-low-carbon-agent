# 中央调度升级与验证 · 2026-12-13

依据 [执行设计](../design/central-react-20261213.md) 和 [只读取证设计](../design/central-react-loop-2026-12-13.md)。本地核查日 2026-12-13。以 20261212-235055-7966b0 的 manifest 为准，其不包含 turn_runtime.py 或 agent/loop，取证设计开头对旧版本的描述混入了当时工作区的代码。

## 已实现

- 增强聊天每次请求独立调度，行动绑定可信适配器，按真实父子关系、先后、结果记录。RunContext 控制取消、身份和预算，等待时停止继续查路线。下一次用任务状态接续，不持久化执行闭包。领域每轮最多三次执行，重复缺口停止，修订还受各领域策略约束。
- CentralLoop 在相同调度器内安排只读材料。一般问答可多用一次受预算约束的模型决策，选择个人 Wiki、图谱、记忆的子集，最多两项，失败回到规则。规则控制必要的知识检索和业务表单。模型没有写权限或交付权限。图谱词面关联仍为未核实背景。调度器的上限为 64 个行动，嵌套深度 8。
- 已接入地图、城市到达、接驳、读取证据、方案比较、模型工具及行程交付检查。客户端尊重服务端禁止标记，旧记录仍过本地报告检查。步骤可展开，展示行动和校验结果。保留原有传输方式。
- 长期结构化记忆与会话状态的默认路径延后到创建实例时解析。未选择长期记忆时跳过额外召回。没有修改库结构，也没有启用管家。

## 可复核实验

初始 348 项通过。扩充到 419 项后有 7 项失败。将直接调用工具的测试改成走调度器并断言父阶段，候选待确认的日志断言改成 waiting_user。原 8000 旧接口已被服务代码明确关闭，验证其仍拒绝执行，并迁移成功路径到增强聊天路由，真实工具使用合成地图返回。456 项中发现一次跨测试目录打开旧记忆库，修复路径绑定后重跑。

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py tests/test_central_loop_20261213.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py tests/test_turn_runtime_20261213.py tests/test_http_entry_closure_loop65.py tests/test_chat_polling.py tests/test_session_state_20261212.py tests/test_structured_memory_and_obsidian_sync_20261211.py
node tests/choice_first_ui.cjs
node tests/travel_report_final_gate_20261211.cjs
```

定向回归 464 项通过，24 条警告，82.15 秒。两项无头 Edge 检查通过，候选交互宽度为 360、390、1280 和 1440 像素。浏览器使用本机全局 Playwright 和 Edge。不是全仓、200 并发或跨模型效果评测。

## 发布与回退

生产数据 19 个 SQLite 库用只读连接执行 backup 并逐库 quick_check 通过，保存在本机受限目录 .public-run/backups/pre-central-react-20261213。保留上个不可变版本 20261212-235055-7966b0，回退时通过受管服务重新指向旧快照，保留新产生的用户数据。


执行 `.\.venv\Scripts\python.exe scripts\public_server.py deploy --ready-timeout 150`。新快照 20261213-011015-449ebe 从 starting 到 connecting 后进入 running，较旧清单 15 个文件变化，均比对发布快照、清单、工作区 SHA-256 一致，未删除原清单文件。旧独立 ReAct 路由保持关闭，线上由增强聊天共用 TurnRuntime。

本机 8001 和 [公网](https://greenagent.top) 首页与 /api/ready 全部 HTTP 200，首页均命中新的行动详情和报告门禁标记。`node tests/itinerary_public_smoke_20261208.cjs` 通过，核对地图脚本、样式、报告脚本版本和移动端路线聚焦、无匹配时入口，页面错误 0。该冒烟使用模拟业务数据，独立账号测试另记。

## 公网独立账号验收

运行 `TRAVEL_PUBLIC_UI=1`、`TRAVEL_E2E_URL=http://127.0.0.1:8001` 下的 `node tests/real_account_travel_e2e_20261212.cjs`，仅本机初始化临时账号和配置，公网浏览器登录后从 390×844 页面走真实 durable 任务。结果 passed，cleanup=true，无重复询问出发点。脚本在每轮检查 runtime 和实际行动顺序，末轮实际展开明细并读取报告 iframe。

| 轮次 | 观察 |
| --- | --- |
| 1–3 | 表单等待，未触发 Wiki、图谱、地图或出行规划 |
| 4 | 风格确认后检索 Wiki、图谱与地图，仅展示候选 |
| 5–7 | 按站确认，未提前调用跨城到达和交通方案比较 |
| 8 | 确认第 4 站后派发住宿只读取证，返回候选，继续等待 |
| 9 | 确认酒店后查跨城到达、接驳，校验、比较、检查报告，才展示 HTML |

4 个地点、2 个相邻路段、2 次住宿接驳通过核验，跨城到达 verified，图谱累计命中 2，不能据此认定图谱改变了排序。得到 1 组去重方案，铁路到站接驳未验证。房价由测试输入，未核实实时房态。复核运行中，服务与隧道重启次数均为 0。

本次覆盖一个移动端跨城场景。家庭节能、通用问答为隔离回归，模型可选取证使用模拟返回断言，未用公网账号单独验证。下一步用独立留出任务对比规则与模型取证的增量成本、延迟和效果，补齐不同交通组合与车站接驳的实测覆盖。
