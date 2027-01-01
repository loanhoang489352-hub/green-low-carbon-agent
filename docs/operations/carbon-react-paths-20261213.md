# 2026-12-13 城际覆盖、ReAct 再决策和图谱路径验收

对应[设计和资料核对](../design/carbon-react-paths-20261213.md)。对照[前版记录](observation-planning-20261213.md)。使用合成任务和临时账号，只归档脱敏计数与计算结果。

## 原因、实施和依据

- 出行解析原来丢弃出租车距离。当前保留有效米数并转换为公里。跨城混合路线按[附录 F 表 F.1，PDF 第 34 页](https://zxd.catarc.org.cn/kfs/file/downportal?md5=3aefc60b9673dfc72ba53e67c67085bf#page=34)的生命周期参考口径重新登记 ccg2022-f1-r2。2026-12-13 使用原文与 pdftotext 双重核对，资料是征求意见稿，引用 CCG 2022。按柴油出租车情景、北京地区高铁参考值与综合铁路客运代理分别披露。独立出租车历史 CO₂ 继续独立，不能与 CO₂e 混加。长途总分里程允许差额为总里程的千分之一，下限 50 米，上限 1 公里，公开差额，不分摊到铁路。未知方式、超差、缺失出租车距离不强算全程。
- 使用上版已停用测试账号的分段记录，读取原始线路总里程、已计段和出租车接驳里程，向 assess_route_carbon 回放。历史铁路小计 33.284 kg CO₂e/人次，加入已有接驳分段后为 33.7676 kg CO₂e/人次，差额 231 米单列。仅为同一输入的离线情景对照，没有修改历史库。
- 模型原有调度后新增 loop.review。首查未取得当前核实文档且模型方案获准时，检查本轮公开概念的覆盖情况，按缺口选择本地文档或图谱。选取回查词必须出自本轮输入和受控术语。控制器与模型共享至多两个可选动作，不二次请求调度模型。控制器不能增加个人记忆读取或修改交付条件。相同请求的个性化记忆有结果也不能替代缺失的公共资料。现有缓存指纹已经包括检索上下文。
- 使用单条参数化 Cypher 查术语、文档、邻接术语，核对本体版本、本地文件哈希、受控标签及正文邻近性。优先覆盖不同查询主题，对外只返回原有上限的文档、最多 6 条带编号路径。问答检索片段、行程提示和可展开的检索参数使用这些线索。共现不等于核实关系。实际本地 Neo4j 新查询第一次编译有一次超时，随后实查出行、概念比较、家庭节能各 2 篇文档，分别有 3、4、5 条共现路径。该数据是本机样本，不能保证所有主题命中。

## 测试与交付

初次定向检查发现生命周期标注缺失，以及因子变更使原测试的时间最优和碳排最优合并，补明标签并调换合成时长保留独立比较的目的。初次 ReAct 测试里取消模拟只识别普通 Exception，改为包含 JobCancelled 的 BaseException。原断言假设有记忆就不再补公共资料，已更新为验证补查实际参数和执行来源。

```powershell
$env:PYTHONUTF8='1'; $env:ENV_FILE='.public-run/isolated-no-env'; $env:DATA_DIR=(Join-Path (Get-Location) ('.public-run/auth-check-'+[guid]::NewGuid())); .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py tests/test_central_loop_20261213.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py tests/test_turn_runtime_20261213.py tests/test_http_entry_closure_loop65.py tests/test_chat_polling.py tests/test_session_state_20261212.py tests/test_structured_memory_and_obsidian_sync_20261211.py tests/test_structured_itinerary_loop6.py tests/test_stream_atomic_delta_20261115.py tests/test_stream_runs.py tests/test_chat_concurrency.py tests/test_durable_run_cancellation_loop34.py tests/test_durable_wait_cancellation_loop36.py tests/test_admission_cancellation_loop41.py tests/test_command_terminal_atomic_loop64.py tests/test_domain_actions_20261213.py tests/test_http_before_warmup_20261115.py tests/test_auth_e2e.py tests/test_e2e_real_auth.py tests/test_p5h_kb_rag.py tests/test_knowledge_sync_strategy.py tests/test_login_warmup_20261213.py tests/test_observation_planning_20261213.py tests/test_comparable_carbon_20261213.py tests/test_graph_action_relevance_20261213.py tests/test_carbon_accounting.py tests/test_carbon_ledger.py tests/test_carbon_scenario_estimation.py tests/test_travel_carbon_evidence.py tests/test_carbon_tools_accounting.py tests/test_legacy_carbon_tools_truthfulness.py tests/test_carbon_mcp_recommendations.py tests/test_report_observation_20261213.py tests/test_carbon_react_paths_20261213.py tests/test_factor_registry_integrity.py tests/test_transport_release_contract_20261029.py tests/test_travel_calculation_evidence_20261115.py tests/test_travel_turn_quality_20261212.py
$env:PYTHONUTF8='1'; $env:ENV_FILE='.public-run/isolated-no-env'; $env:DATA_DIR=(Join-Path (Get-Location) ('.public-run/testdata-'+[guid]::NewGuid())); .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.public-run/test-$([guid]::NewGuid()) --tb=short  tests/test_carbon_react_paths_20261213.py tests/test_factor_registry_integrity.py tests/test_transport_release_contract_20261029.py tests/test_travel_calculation_evidence_20261115.py tests/test_travel_turn_quality_20261212.py tests/test_graph_action_relevance_20261213.py tests/test_neo4j_projection_20261211.py tests/test_observation_planning_20261213.py tests/test_central_loop_20261213.py tests/test_comparable_carbon_20261213.py --disable-warnings tests/test_carbon_scenario_estimation.py tests/test_trip_strategies.py tests/test_domain_actions_20261213.py
node --check tests/real_account_travel_e2e_20261212.cjs
```

扩展回归 1034 通过，30 条警告，98.18 秒。最后调整来源说明、异常结构保护后，重跑相关子集 174 通过，5 条警告，3.55 秒。两次计数有重叠。另有前期碳排 91 项检查。

生产备份 .public-run/backups/pre-paths-20261213，19 个库分别 backup 和 quick_check 正常。执行 .venv 的 python scripts/public_server.py prepare，13 个新增或变更的运行文件与冻结清单和工作区 SHA-256 一致，无移除文件。切换前持久运行表在途 0。受管 stop 后 start --ready-timeout 150，新版 20261213-100149-cebe91 已运行，初始化完成，本机及公网首页与 /api/ready 都返回 200。原 20261213-094131-66cd38 为回退点，无表迁移，不覆盖用户库。管家保持原状态。

## 临时账号公网核验

从项目根执行下列命令，注册和账号配置走本机受管服务，通过手机宽度 Edge 访问自有公网。

```powershell
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:TRAVEL_PUBLIC_UI='1'
$env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
node tests/real_account_travel_e2e_20261212.cjs
$env:DOMAINS_PUBLIC_UI='1'
node tests/real_account_travel_e2e_20261212.cjs
```


两组真实账号验收均 passed，cleanup=true。测试账号停用并清除其模型密钥。手机端走持久运行，前八轮无最终报告，第九轮确认酒店后交付，四站逐个确认、无重复起点。首批比较合并成一组后，触发 model_if_single 的少步行目标，得到第二种组合。3 条接驳全部核验，含铁路到站。技能市场可用，行动记录可展开。

- 两组组合各有 3/3 段点估值，均实际在 HTML 展开核对过。上轮同类场景各 2/3 段，此处为样本观察，地图返回可变化。铁路候选 2 条，含出租车段 1 条，分项乘积及假设核对通过。仅第 1 段有同口径的低碳比较，其余按时间。3 段只包括单程抵达与日内站间，返程、住宿能耗及单列接驳未加入。不能由此认定全程最优或实际减排。
- 图谱最终阶段 2 篇文档、3 条受控路径，匹配 1 个路段行动并提升其顺序，4 条提醒中 2 处位次变化，入选集合未变。验证了正文和 HTML 与排序及依据一致。词面共现没有升级为核实关系。
- 公网问答首查 3 篇，当前核实 0 篇，模型选择 Wiki 与图谱，前者无可用数据，后者命中，完成作答。本次两个名额用完，reviews 为空。家庭节能独立会话 3 项建议均有来源，模型排序应用，预览成功，下载 200。
- 另将本次冻结版 src 放在独立 Python 进程的导入首位，使用真实本机 Neo4j 的 retrieve_graph_knowledge，复用 tests/test_carbon_react_paths_20261213.py 的 adaptive 模式。以空调与节电两主题为例，模拟一次模型空选和两种首查，初始文档为空时依次出现 missing_topics → graph.read（6 条路径）→ path_to_document → knowledge.refine，两主题都已出现时仅 covered → stop。两种都只有一次模拟调度，不请求付费模型。此为控制器对照，未把模拟选择当作公网模型的自主触发。
- 仍需验证更多真实地图的缺段和车型覆盖、跨地区适用性、多主题证据充足率及真实用户采纳率。控制器判定是否提及主题，不能凭出现关键词判断答案一定正确。既有启动预热与图谱失败降级继续保留。
