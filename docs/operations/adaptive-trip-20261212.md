# 跨城重规划与取证验收

2026-12-12，[设计](../design/adaptive-trip-20261212.md)。与上版相比，增加领域交付前输入依赖检测，逐站确认后才开放住宿，自动打开待确认日，已选住宿复用。跨城多日且有版本、明确跨城起点的任务默认允许最多两种只读子任务（住宿、公开阅读），仍按预算、身份、版本和来源核对，父任务统一等待窗口 7.5 秒，环境变量 GREEN_AGENT_READONLY_SUBAGENTS=0 可停。没有通用自由派发。ReAct 保留最多一次证据修订，决策按每轮输入重算。

图谱仅传枚举主题。Neo4j 取回两份哈希一致的文件，宽泛交通主题对照未改序。发现 900 字截断丢失命中，改为全文内验证匹配词。限定步行后仍两份命中，在公交接驳和步行两条合成建议中步行前移。用户明确选择固定优先，词面关联不能证明路线、因子或总体效果。非沙箱本机只读查询通过，沙箱曾报 URLError。

## 实测

    ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py
    ./.venv/Scripts/python.exe -m pytest -q -s -p no:cacheprovider tests/test_chat_concurrency.py -k two_hundred --basetemp=.public-run/test-$([guid]::NewGuid())
    .venv/Scripts/python.exe scripts/benchmark_durable_runs_200.py
    node tests/itinerary_map_ui_20261029.cjs
    node tests/itinerary_public_smoke_20261208.cjs

239 通过，22 警告。Edge 合成 390/1280 通过。HTTP 首轮在沙箱连接超时，非沙箱复测 200/200、P95 0.618 秒。监听积压 64 调为 256 后，两个隔离测试通过，200/200、P95 0.394 秒、最大 0.405 秒。不能从两次样本推导性能增幅。SQLite 持久化另测 8 工作者、192 排队，完成 200、失败 0，整批约 15.75 秒。均为模拟任务，未测两百路真实模型和地图。

## 技能市场与部署

19 个库备份 .public-run/backups/pre-adaptive-trip-20261212，quick_check 通过。首版 20261212-222927-18aeaa 公网资源哈希、ready 及移动测试通过。首次公网真实账号登录后等待 jobs 超时，已清理。网页优先 runs，补充双传输支持。

发现本地和首版 low-carbon-travel 均为 unreviewed_revision。离线审查将两个套件分目录并拒绝相同报告摘要。未触发管家或 Agent 经验自动激活。采用既有的三条报告跨账号、隐私与过期校验及三条旧渲染回归，另跑 JS 报告合同 22 项。属于兼容性验证，不证明学习效果。版本评审及回滚记录在 data-dev/skill_rsi/low-carbon-travel-3d5965ba82c49fee.json。

    node tests/travel_report_contract_20261115.cjs
    ./.venv/Scripts/python.exe scripts/skill_rsi.py evaluate --name low-carbon-travel --discovery-id early-report --discovery-id arrival-comparison --discovery-id carbon-unknown --holdout-test tests/test_travel_report_followup_20261208.py::test_followup_does_not_cross_account_or_conversation --holdout-test tests/test_travel_report_followup_20261208.py::test_followup_rejects_private_and_oversize_snapshots --holdout-test tests/test_travel_report_followup_20261208.py::test_followup_does_not_reuse_unvalidated_or_superseded_route --regression-test tests/test_travel_report_assets_20261115.py::test_static_route_serves_shared_skill_renderer_and_not_a_missing_web_copy --regression-test tests/test_travel_report_assets_20261115.py::test_preflight_keeps_zero_unknown_and_partial_itinerary --regression-test tests/test_travel_report_assets_20261115.py::test_page_loads_and_invokes_shared_renderer_for_live_and_history_messages --promote
    ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_skill_rsi_20261206.py tests/test_skill_market_quality_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) --tb=short
    .venv/Scripts/python.exe scripts/public_server.py deploy --ready-timeout 150
    .venv/Scripts/python.exe scripts/public_server.py status
    $env:TRAVEL_PUBLIC_UI='1'
    $env:NODE_PATH='C:/Users/25034/AppData/Roaming/npm/node_modules'
    $env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
    node tests/real_account_travel_e2e_20261212.cjs

市场及 RSI 初次 6 过 1 失败，审核后 7 通过。市场修复上线 20261212-223744-3954bb，连接中公网 502，running 后本机就绪、公网 200。架构回退目标 20261212-220831-a35543。


## 追加公网复验

公网真实隔离账号使用本机注册和密钥设置，再从公网 Edge 390px 登录、发起持久化 runs、实际点击表单和地图。第二次首轮后等待超时，发现发送锁在表单可点击后才延迟 300ms 释放。解除延时后，node tests/stream_one_bubble_20261212.cjs 和 node tests/travel_form_ui_20261206.cjs 通过，发布 20261212-224445-22ca02。第三次已连续提交两项表单，但待确认地点的决策仍为 partial_evidence。

解除确认与取证灰度的耦合，明确起点进入派发范围判断，更新旧测试断言为等待用户且第一天第一站。239 项首次有一条原来期望 done 的旧测试失败，更新后 30 项专项、239 项组合全部通过。最终发布 20261212-225348-24f66e。第四次 8 轮完成、无提前报告，但严验收发现子任务数为零。读取受管服务的两个开关，生产灰度为 5%，本次走串行取证。调整 .env.prod 的 GREEN_AGENT_READONLY_SUBAGENTS_PERCENT 为 100，执行 .venv/Scripts/python.exe scripts/public_server.py restart-app --ready-timeout 150，原隧道保留，本机就绪。仅限跨城多日版本化任务，恢复灰度可改回 5 后执行同一重启命令。此前各轮失败均返回 cleanup=true。

最终复测通过。公网真实账号 8 轮，初次补日期和住宿、不重复询问出发点，第三至七轮 ask_user，逐站确认四次、相邻段核验两条，住宿只读派发 1 次且 found，最后选酒店才 deliver。图谱命中 1，市场接口可安装，报告 iframe 仅末轮出现，含逐日、跨城、住宿和绿色行动，浏览器脚本错误 0，cleanup=true。该样本没有派发公开阅读任务，不代表任意目的地或大规模真实并发效果。
