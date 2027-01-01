# 2026-12-13 依据首查结果调整行动与交付

对应[整体设计](../design/observation-planning-20261213.md)、[图谱](../design/graph-action-relevance-20261213.md)、[分段排放](../design/comparable-carbon-20261213.md)、[受理压测](admission-performance-20261213.md)和[报告与市场验收](report-observation-20261213.md)。基准为 20261213-020447-a57a17。实验记录仅保留合成测试数据与脱敏结果。

## 实施范围

通用问答的必要知识检索移到调度前。调度模型只收到统计和用户问题，单次调用最多追加两个只读行动。仅在缺乏当前已核实资料且首查服务可用时开放一次原问题子串补查。保留文档原有等级，交错去重保留前 5 条。可指定首个可选行动未命中时执行第二个，无效行动不能被过滤后错误重接条件。可见轨迹给出状态、次数、分支和执行结果。跨城沿用一轮候选提议，给出仅一组方案时可选的费用或步行比较目标，必做校验仍由服务端控制。

图谱文档须回核本地哈希，在单篇内匹配明确出行提示，排除否定、仅列表或不相关信息。只对地图已核验的实际路段提醒排序，保留用户偏好与已确认选择，成对比较前四项的位次和入选。聊天和 HTML 展示同样的提醒及依据。文档不能证明路线、价格、碳排。合成对照包含能改变排序、已优先无需变化、天气、无关词、否定和跨文档反例。

交通组合逐段保留每人次单位、边界、因子版本与来源，已查范围是进城单程和已选日内站点之间。不把住宿接驳、返程和住宿排放算进该范围。因子是既有情景估值，未补造缺段。单一铁路类型部分里程可由总分差推算时须标明，缺失或范围重叠不强行排名。比较候选须口径一致，CO₂ 与 CO₂e 不相加。详见报告专题。

## 复核

首次扩展回归 983 通过，1 项旧测试失败。旧测试仍希望通过独立 /api/agent/react 调用模型，该路径已有持久运行协议门禁。保持此路径 503 与 EXECUTION_PROTOCOL_NOT_READY，新增实际增强聊天入口的认证身份和参数隔离断言。补齐模拟密钥存在性后单测及整组重跑通过。以下为从仓库根目录运行的隔离命令，984 通过，30 条警告，98.91 秒。

```powershell
$env:PYTHONUTF8='1'
$env:ENV_FILE='.public-run/isolated-no-env'; $env:DATA_DIR=(Join-Path (Get-Location) ('.public-run/auth-check-'+[guid]::NewGuid())); .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py tests/test_central_loop_20261213.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py tests/test_turn_runtime_20261213.py tests/test_http_entry_closure_loop65.py tests/test_chat_polling.py tests/test_session_state_20261212.py tests/test_structured_memory_and_obsidian_sync_20261211.py tests/test_structured_itinerary_loop6.py tests/test_stream_atomic_delta_20261115.py tests/test_stream_runs.py tests/test_chat_concurrency.py tests/test_durable_run_cancellation_loop34.py tests/test_durable_wait_cancellation_loop36.py tests/test_admission_cancellation_loop41.py tests/test_command_terminal_atomic_loop64.py tests/test_domain_actions_20261213.py tests/test_http_before_warmup_20261115.py tests/test_auth_e2e.py tests/test_e2e_real_auth.py tests/test_p5h_kb_rag.py tests/test_knowledge_sync_strategy.py tests/test_login_warmup_20261213.py tests/test_observation_planning_20261213.py tests/test_comparable_carbon_20261213.py tests/test_graph_action_relevance_20261213.py tests/test_carbon_accounting.py tests/test_carbon_ledger.py tests/test_carbon_scenario_estimation.py tests/test_travel_carbon_evidence.py tests/test_carbon_tools_accounting.py tests/test_legacy_carbon_tools_truthfulness.py tests/test_carbon_mcp_recommendations.py
node tests/stream_admission_20261213.cjs
node tests/stream_framing_20261115.cjs
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:GREEN_AGENT_BROWSER_EXECUTABLE='C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
foreach ($name in 'stream_one_bubble_20261212','choice_first_ui','travel_report_final_gate_20261211') { node "tests/$name.cjs"; if ($LASTEXITCODE -ne 0) {exit $LASTEXITCODE} }
```

各项 Node 检查通过，包含流式状态与正文共用消息，候选先选后交付，最终报告门禁，暂停、退避、幂等与分帧。另有 4 种宽度的报告试验，见报告专题，不与上述数量累加。

## 发布

切换前发现旧快照的状态文件仍写 running，但受管 status 为 stopped，本机 8001 无监听，公网就绪返回 530。本机 Neo4j 7474 正常。先用 scripts/public_server.py start --ready-timeout 150 恢复旧版本，本地和公网就绪和首页返回 200。未确定此前退出的原因，管家自动化未变。

通过 sqlite3.backup 备份 data-prod 下 19 个库至 .public-run/backups/pre-observation-20261213，逐个 quick_check 正常。旧服务在线时先执行 scripts/public_server.py prepare，冻结 20261213-093350-2c90df。比对旧清单、工作区与发布 SHA-256，22 项新增或变更一致，无删除。确认持久运行表 running / queued 共 0 后，执行受管 stop 和 start --ready-timeout 150。可回退至旧快照 20261213-020447-a57a17，无需覆盖业务库。新版首页、就绪本机和公网均 200，两个脚本参数均为 20261213.1。通过 node tests/itinerary_public_smoke_20261208.cjs，验证公网资源哈希、移动地图聚焦、未匹配入口，页面异常为 0。

## 账号验收

使用 node tests/real_account_travel_e2e_20261212.cjs，TRAVEL_E2E_URL 指向 http://127.0.0.1:8001，TRAVEL_PUBLIC_UI=1。COLD_LOGIN_ONLY=1 时本机首次登录 285 ms，确认身份及清理成功。DOMAINS_PUBLIC_UI=1 验证公网问答与节能，省略额外标记验证公网跨城。手机视口 390 × 844，独立临时账号，真实服务端注册与配置，公网重新登录。

首次公网运行中，知识问答严格按 knowledge.search、loop.decide、wiki.read、graph.read、answer.compose 执行，首查 3 篇，当前核实 0 篇，模型选择了补充来源，未触发关键词补查。节能 3 条都有来源，模型排序生效，预览与下载 200，两个对话隔离。跨城第 9 轮确认住宿后才交付，四站与住宿均已选择，没有重复问起点。实测首批去重后只剩一组走法，触发模型的 if_single 步行对比后得到第二组。碳排区间重叠未作高低断言。两次账号清理成功。

跨城脚本整体未通过。初次图谱检索日志见 TimeoutError，见合成账号对应运行的结构化结果，提议阶段未命中。最终阶段检索有明确行动信号，改变两个排序位置，但只有影响记录，漏记重新查询的命中数，导致累计命中检查失败。同一合成行程一组仅 2/3 段完整，另有部分可核算的城际交通，原摘要过于突出步行零值，另一组 3/3 段有估值。此为本次测试观测，不能外推实际减排量。

按[设计修订](../design/observation-planning-20261213.md)共用提议与最终确认的图谱取证入口，区分阶段、按轮次记录命中数和数据状态，排序变化单独披露。已配置本机图谱时，已有的启动预热线程在模型初始化成功后预读一次固定出行词，查询失败仍能服务，不缓存私有上下文或跨轮证据。缺段摘要保留已知部分单独小计，不能加成全程总数。浏览器验收加强为最终确认轮必须独立取得图谱文档并核对部分小计。确认页必须同时核对每条建议与依据、展开每个交通组合的各段。

重跑前备份至 .public-run/backups/pre-graph-recheck-20261213，19 库逐个 quick_check 正常。隔离运行 python -m pytest -q tests/test_graph_action_relevance_20261213.py tests/test_comparable_carbon_20261213.py tests/test_http_before_warmup_20261115.py，37 项通过。

## 第二次验证和发布

上述 pytest 整组再加 tests/test_report_observation_20261213.py，994 项通过，30 条警告，93.11 秒，包含前述 37 项。再次 prepare 生成 20261213-094131-66cd38，相比 093350 只有 handler.py、comparable_carbon.py 与 agent_warmup.py 三处变化，较初始 020447 共 23 个运行文件哈希与工作区、冻结清单一致，无删除。切换前持久请求在途 0。包含切换、轮询和网络检测的复合命令被运行环境拒绝，没有执行。重新检查在线和准备版本后，独立使用受管 stop 与 start --ready-timeout 150，再单独只读核验。服务端与隧道重启计数为 0，启动日志确认智能体预热完成。本机与公网首页、就绪均 200，报告与流式脚本缓存参数都已更新，移动端地图和脚本哈希检查再次通过。最近回退点 20261213-093350-2c90df。


## 094131 真实账号结果

同一脚本再次使用两个独立临时账号，域测试与跨城测试均 passed、cleanup=true，测试身份已停用，测试密钥删除。未使用日常账号。受管状态在上海时间 09:46 复核为 running、local_ready 和 supervisor_alive 均为真，两类重启次数均为 0。

- 问答首查 3 篇，当前核实 0 篇，实际次序为 knowledge.search → loop.decide → wiki.read（无资料）→ graph.read（条件满足，执行并命中）→ answer.compose。单次模型决定备用行动，真实轨迹验证分支执行。未触发关键词补查，补查验证仅见隔离案例。检索成功不能证明每篇均被引用或内容正确。
- 家庭节能独立会话 3 条行动各有 source_ref，模型排序实际应用，通过 domain.validate，预览成功，凭测试账号下载 200。
- 跨城从 390 像素宽公网页面进入，先收日期、住宿与风格，逐站确认 4 处，确认酒店后第 9 轮交付，未重复问起点。住宿取证成功，3/3 条接驳核验含铁路到站。报告及可展开的执行详情均通过。技能市场返回适配包可用。图谱两个阶段累计命中 4 次，最终轮 2 篇，不能当成 4 篇不同文档。2 种出行提示中 1 项与已核实路段匹配，前四条提醒中有 1 条上移、2 处位次改变，入选集合相同。逐条核对了聊天和 HTML 的行动与依据。
- 2 组不同走法，少换乘与时间优先合并，低碳目标仅第 3 段有可比依据，其余按时间。两组均为 2/3 段完整，部分段已有的小计单列，不提供全程确定值。报告逐组展开核对 6 行。没有证据证明某一组全程排放更低。
- 本机并发试验只覆盖本轮相同的受理实现及隔离任务，见[受理记录](admission-performance-20261213.md)。未进行 200 个真实付费模型的并发压测。未改变管家自动化。下一步应补齐城际段缺失的方式、里程和同口径因子，增加不同地区、季节与行动偏好的独立对照样本，并定位此前离线原因。单轮排序改变不能证明用户采纳或整体质量提高。

