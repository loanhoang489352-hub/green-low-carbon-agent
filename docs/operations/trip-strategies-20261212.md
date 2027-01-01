# 旅行风格与多方案验收 2026-12-12

[设计](../design/trip-strategies-20261212.md) · 比较基线 20261212-232137-e68d49。原流程没有旅行主题，酒店只按地点展示。假设是在问卷与景点选择之间提供可跳过的方向能让用户主动约束推荐。本次检查交互及数据一致性，未做真实用户满意度或减排效果实验。

## 实施

多日城市行程补齐基础条件后提供自然、人文和紧凑三个逐日示例或自由组合。按当前文字线索、确认过的公共交通习惯推荐顺序，选择与可选间夜预算留在本次任务。复用原模型调用，调整候选生成指令、非指定景点搜索词、片区和名称排序。指定站优先，不在候选期生成成品。酒店报价按用户自行获取的数字在本地筛选，不上传报价，无实时库存。

在已确认顺序和可用线路中按碳、时间、段内换乘分别组合，相同方案合并。相邻路段和单程到达可比较，缺失数据不算零，直接运行与全生命周期含义不同。按既有地图预算额外尝试最多三段住宿接驳，铁路需地图实际提供到站坐标。未覆盖全部跨城往返和长行程，不声称包含所有时间窗的全局最优。报告、聊天与历史投影同步，站点和住宿选择沿用任务身份校验。

## 测试与发布

- 修正城市名称被当作景点导致风格环节跳过、仅一天一个地点的旧数据缺索引、旧测试仍要求直接出结果。回归 346 通过，22 警告。另补充检索差异及跳过风格，方向专项 7 通过，存在重叠。命令如下。
```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_trip_strategies.py  --basetemp=.public-run/test-$([guid]::NewGuid()) --tb=short --disable-warnings
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
node tests/choice_first_ui.cjs
$env:GREEN_AGENT_BROWSER_EXECUTABLE="${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
node tests/travel_report_final_gate_20261211.cjs
node tests/travel_report_contract_20261115.cjs
```
- 360/390/1280/1440 视口合成浏览器测试覆盖键盘、预算内、超额、未知价与筛选空状态，报告提前输出拦截通过，渲染合同 22 项通过。
- 备份 19 个生产 SQLite 库到 .public-run/backups/pre-trip-strategies-20261212，quick_check 全部 ok。第一版 20261212-234502-c59b03 公网 9 轮到达交付，2 组交通组合、2 段接驳，报告通过，但技能市场安装状态失败。审计确认变动包只改共享报告资产，旧摘要被正常门禁拦截。使用三个独立渲染场景与三个旧回归运行 skill_rsi 并提升，回退记录 data-dev/skill_rsi/low-carbon-travel-b46e4a1c90fe44cb.json。技能审核及渲染隔离用例另跑 10 项通过。没有修改模型或放宽质量检查。
```powershell
.\.venv\Scripts\python.exe scripts/skill_rsi.py evaluate --name low-carbon-travel --discovery-id theme-selection --discovery-id strategy-objectives --discovery-id lodging-legs --holdout-test tests/test_trip_renderer_holdout.py::test_style_inert_markup --holdout-test tests/test_trip_renderer_holdout.py::test_no_room_price_claim --holdout-test tests/test_trip_renderer_holdout.py::test_separate_transfer_gap --regression-test tests/test_travel_report_assets_20261115.py::test_static_route_serves_shared_skill_renderer_and_not_a_missing_web_copy --regression-test tests/test_travel_report_assets_20261115.py::test_preflight_keeps_zero_unknown_and_partial_itinerary --regression-test tests/test_travel_report_assets_20261115.py::test_missing_renderer_fails_as_unavailable_not_empty_success --promote
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_skill_rsi_20261206.py tests/test_skill_market_quality_20261206.py tests/test_trip_renderer_holdout.py --basetemp=.public-run/test-$([guid]::NewGuid()) --tb=short --disable-warnings
.\.venv\Scripts\python.exe scripts\public_server.py deploy --ready-timeout 150
.\.venv\Scripts\python.exe scripts\public_server.py status
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
node tests/itinerary_public_smoke_20261208.cjs
$env:TRAVEL_PUBLIC_UI='1'
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
$env:TRAVEL_E2E_URL='http://127.0.0.1:8001'
node tests/real_account_travel_e2e_20261212.cjs
```
- 受管新版 20261212-235055-7966b0 已冻结，运行清单与工作区 SHA 一致，技能审核摘要 b46e4a1c90fe44cb。发布期间公网隧道 QUIC 连接超时出现 530，监督器自动重连一次后恢复，未修改网络配置。公网 https://greenagent.top/api/ready 返回 200，样式与报告按原字节核验（首次测试误归一换行已纠正），地图按服务端实际文本核验。三份资源 SHA、移动端地图聚焦和未匹配站入口通过，页面错误 0。回退需配套恢复 20261212-232137-e68d49 与其原审核摘要，无表结构迁移。
- 最终公网独立真实账号在 390 宽移动视口完成 9 轮。第 3 轮收集风格，第 4 至 8 轮 ask_user，确认四站后选酒店，预算筛选生效，第 9 轮 deliver。两段景点交通与两段住宿接驳核验通过，单程到达已核验，少换乘和时间优先合并为一组，另有低碳优先。没有取得单独的车站接驳，铁路到站分支仅合成测试通过。图谱命中 2 项，不证明改变决策。无重复询问出发点和提前报告，HTML 内容与技能市场可安装状态通过，账号已清理。后续需要真实车站接驳样本、房态报价来源和非指定景点风格的实地评估。
