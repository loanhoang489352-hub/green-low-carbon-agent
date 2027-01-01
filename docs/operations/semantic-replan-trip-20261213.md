# 2026-12-13 语义边、重规划、全旅程核算实施记录

依据见 [设计](../design/semantic-replan-trip-20261213.md)。基线为 20261213-100149-cebe91。仅记录脱敏聚合。管家未启动。

## 实现

- config/low_carbon_ontology.yaml 增补有方向的关系约束，src/knowledge/semantic_edges.py 按句式和受控词表提取。Neo4j 以 SEMANTIC_CANDIDATE、green-semantic-v1 管理，MERGE 键区分方向、谓词和出处。查询同时校验文档哈希、版本、原文指纹和端点，优先覆盖不同主题。问答使用标明不确定性的摘录，出行排序仍需匹配实际地图路段。词面路径不作因果或因子。
- src/agent/loop 在多主题、未核实现时证据、首项有效且有预算时，首查后模型规划，再提供受控主题与命中统计让模型改查图或原问题短语、停止或回退。两次调度输出上限共 256 tokens，保留生成预算。显式条件分支优先。跨城路线只在初查合并成一组且有多项可行目标时再选比较顺序。至多增加一次短决策，提供商可能另计输入与时延，未做零新增费用承诺。
- src/agent/travel/trip_carbon.py 在已确认的跨城城市日程上补查到达参考点到首站及末站到原起点。共用地图预算，按已选日程对齐夜间接驳，铁路备选不重复计入。明确单程不查返程。酒店按中国大陆均值每间夜估算，再均摊。仅同气体且可配合的规划口径输出情景合计，缺项、日程不齐和异口径保留分项。正文及离线 HTML 同源。单点导航、未确认住宿、跨境酒店无完整酒店估值。交通因子与房晚均值并非用户实测，未纳入游览和餐饮。
- 来源与提取日期见设计。生产环境使用 data-prod/knowledge_base，122 篇文档对应 11 条候选，开发目录 127 篇有 12 条。用 scripts.public_server.child_environment 和 Neo4jHttp 更新相关本体定义及 project_semantics，未执行画像或整库重建。两次写入匹配数和图内总数均 11。分别查询出行、碳足迹与碳中和、空调节电，3 次均 ok，分别命中 2、2、1 条语义候选。未验证关系正确率，旧版本失效边由哈希拦截，不在该流程物理删除。

## 本地验收

- 先修复循环中分支放置错误，80 项通过。出行、核算、报告子集 151 项通过。首次大回归 1054 通过、1 失败，取消测试桩使用 Exception 无法抛出继承 BaseException 的 JobCancelled。修复测试桩后，112 项专题通过，含取消透传、越权回退、单程、共住和缺口。
- scripts/skill_rsi.py evaluate --name low-carbon-travel --discovery-id room-sharing --discovery-id return-gap --discovery-id one-way-inert --promote 配合 tests/test_semantic_trip_20261213.py 三项 test_report_* 及 tests/test_trip_renderer_holdout.py 原三项回归，通过隔离门禁。技能 1.5.2，记录 data-dev/skill_rsi/low-carbon-travel-5786f14016eeda12.json。
- node tests/trip_footprint_ui_20261213.cjs 在 Edge 的 360、390、1280、1440 四种宽度均通过键盘、触控展开/收起、无横溢出检查。另运行 stream_one_bubble_20261212、choice_first_ui、travel_report_final_gate_20261211。19 个生产 SQLite 只读备份至 .public-run/backups/pre-semantic-20261213 并通过 quick_check。


## 冻结发布与再验证

- 从项目根目录以 PYTHONUTF8=1、ENV_FILE=.public-run/isolated-no-env、独立 DATA_DIR 和临时目录执行下列回归。最终 1056 passed，30 warnings，135.72 秒，属于选定回归集。取消测试钩子已经实际触发。
```powershell
$env:PYTHONUTF8='1'; $env:ENV_FILE='.public-run/isolated-no-env'; $env:DATA_DIR=(Join-Path (Get-Location) ('.public-run/auth-check-'+[guid]::NewGuid())); .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py tests/test_central_loop_20261213.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py tests/test_turn_runtime_20261213.py tests/test_http_entry_closure_loop65.py tests/test_chat_polling.py tests/test_session_state_20261212.py tests/test_structured_memory_and_obsidian_sync_20261211.py tests/test_structured_itinerary_loop6.py tests/test_stream_atomic_delta_20261115.py tests/test_stream_runs.py tests/test_chat_concurrency.py tests/test_durable_run_cancellation_loop34.py tests/test_durable_wait_cancellation_loop36.py tests/test_admission_cancellation_loop41.py tests/test_command_terminal_atomic_loop64.py tests/test_domain_actions_20261213.py tests/test_http_before_warmup_20261115.py tests/test_auth_e2e.py tests/test_e2e_real_auth.py tests/test_p5h_kb_rag.py tests/test_knowledge_sync_strategy.py tests/test_login_warmup_20261213.py tests/test_observation_planning_20261213.py tests/test_comparable_carbon_20261213.py tests/test_graph_action_relevance_20261213.py tests/test_carbon_accounting.py tests/test_carbon_ledger.py tests/test_carbon_scenario_estimation.py tests/test_travel_carbon_evidence.py tests/test_carbon_tools_accounting.py tests/test_legacy_carbon_tools_truthfulness.py tests/test_carbon_mcp_recommendations.py tests/test_report_observation_20261213.py tests/test_carbon_react_paths_20261213.py tests/test_factor_registry_integrity.py tests/test_transport_release_contract_20261029.py tests/test_travel_calculation_evidence_20261115.py tests/test_travel_turn_quality_20261212.py tests/test_semantic_trip_20261213.py tests/test_skill_rsi_20261206.py tests/test_skill_market_quality_20261206.py tests/test_trip_renderer_holdout.py
.\.venv\Scripts\python.exe scripts/skill_rsi.py evaluate --name low-carbon-travel --discovery-id room-sharing --discovery-id return-gap --discovery-id one-way-inert --holdout-test tests/test_semantic_trip_20261213.py::test_report_shared_room --holdout-test tests/test_semantic_trip_20261213.py::test_report_incomplete_return --holdout-test tests/test_semantic_trip_20261213.py::test_report_one_way_escape --regression-test tests/test_trip_renderer_holdout.py::test_style_inert_markup --regression-test tests/test_trip_renderer_holdout.py::test_no_room_price_claim --regression-test tests/test_trip_renderer_holdout.py::test_separate_transfer_gap --promote
```
- scripts/public_server.py prepare 生成 20261213-103325-75724e，较基线 21 项变更、0 项删除。逐项校验源和冻结文件 SHA256。切换前两次查 stream_runs 运行中及排队数均 0。受管 stop 后 start --ready-timeout 150，上海时间 10:34:59 启动，已预热。内网和 https://greenagent.top 的首页与 /api/ready 均 200，首页使用 travel-report.js?v=20261213.2。node tests/itinerary_public_smoke_20261208.cjs 通过，静态资源哈希匹配、移动端路线焦点与未匹配入口可用、脚本错误 0。
- 需要回退时，先检查运行中的任务并恢复上版冻结清单和服务，保留上版审核摘要。新增语义边带有版本和来源，旧代码不读该边，未改密码或覆盖个人资料。


## 真实账号首轮发现与改进

临时真实账号公网手机端第九轮确认酒店交付。图谱 2 篇、3 条共现路径、2 条语义候选，1 项提醒前移。初版验证程序通过界面检查，但两组均仅 3/7 段、酒店有估值。读取该次测试的脱敏计数和耗时，日内地图 8 请求约 28 秒，独立跨城到达约 14.6 秒，铁路接驳结束累计 12 次共享请求，本地地图 45 秒时限已耗尽，未调返程。另一个真实账号完成首查 → 模型 → Wiki 空 → 模型重新决策 → 图检索 → 回答，图检索约 1.52 秒超时，本轮未使用图谱，节能 3 项建议均有来源且报告下载 200。两账号均清理。

随后调整五个文件，补查往返端点优先，夜间接驳排在铁路备选之前，跳过不会入选的地图请求，独立到达请求只占全轮时钟。Neo4j 单次超时调为 3 秒。真实账号断言增加返程调用次序与至少一组情景全部覆盖。专题 346 项通过，新增真实工具模拟请求和优先级测试后专题文件 14 项通过。再次 prepare 生成 20261213-104055-8aed00，校验与前版差异 5 项、无删除，活动和排队 0，受管 stop、start。

## 修正版核验

服务于上海时间 10:42:06 启动，预热完成。本机和公网的首页、/api/ready 全部 200，报告和流式脚本版本匹配。公网资源验证脚本再次通过，移动端交互无页面异常。对当前冻结代码重复上述大回归，1058 passed、30 warnings，155.17 秒。使用冻结版 src 和正式知识路径调用 retrieve_graph_knowledge，三个主题组各取 2 篇的单次耗时分别为 97、33、47 ms，返回语义边 2、2、1 条。这是三次样本，不能推断负载下的分位数。

真实账号采用以下命令，测试只保存聚合，凭据从本地配置读取，独立临时账号退出、停用和清除服务密钥。

```powershell
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:TRAVEL_PUBLIC_UI='1'
$env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
node tests/real_account_travel_e2e_20261212.cjs
$env:DOMAINS_PUBLIC_UI='1'
node tests/real_account_travel_e2e_20261212.cjs
```

- 问答首查 3 篇，当前核实 0 篇。模型选择读取 Wiki，没命中后真实二次决策为 stop，未查询图谱。节能 3 项均有来源，模型排序、预览和下载通过。cleanup=true。
- 第一次重测出行时，记录脚本把模型选择 fare 当作决定交付，attempts 断言中断，未当成界面验收通过。复核该临时测试的持久结果，模型确实在初次比较后选跨城票价作为新目标，然后领域控制器第 1 次判定交付。图谱 2 条语义候选。两组合交通各 7/7 段，含独立去程、城市到达点至首站、日内两段、夜间两段和独立返程。单人一间一晚的酒店情景按 53.5 kg CO₂e/人计，交通 68.2294、77.4045，两组合规划情景合计 121.7294、130.9045 kg CO₂e/人，仅用于复核算术。共享地图请求 12 次，无时限中断。临时账号已清理。修改脚本按交付事件识别，同时单独校验模型比较目标、允许列表和执行顺序。


- 最终公网复测于 10:47:15 通过，临时真实账号 cleanup=true。手机界面前八轮无报告，4 站逐一确认，无重复询问起点，第九轮选择酒店后交付。实际顺序含 travel.arrival → travel.return → travel.transfer。少换乘、碳排、时间初查合成 1 组，compare.replan 选择 fare，compare.fare 产生第二组。两组均 7/7，缺项 0，住宿与返程有值，分项与合计同前次。逐项核对聊天摘要、HTML 展开、行动明细与技能市场可用性。图检索 2 篇、3 条共现、2 条语义候选，4 条提醒中有 1 条因文档信号与路段相符而前移，未改变入选集合，无法从该对照单独归因给语义边。仅第 1 段有同口径优先比较。最终受管状态 running，服务及隧道重启数均 0。
- 限制与后续验证。未覆盖任意跨国、多城市换酒店、长行程、航班及各类用户混合表达。住宿未获有效地点或夜间任一必需接驳缺失时不合计。单次模型选择只能证明该机制被调用，未做重规划质量与成本的随机对照。后续应采集更广的合成与授权样本，评估每轮用量、覆盖率和关系误提率。
