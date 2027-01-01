# 2026-12-20 出行偏好与推荐一致性
[设计](../design/focus1220.md)。基线 test_live_preview_20261220 与 test_profile_sync_1220 共 12 通过。Edge 新增断言在旧代码复现 JSON 序列化后推荐第三项却聚焦第一项、过滤后单项误标方案2、候选为空仍能确认。
- web/index.html 用可见候选原索引同步编号、确认和地图初始焦点。选择标识优先，旧数据用唯一字段组合，过期标识和多解不授予推荐标记。无候选时不显示确认和导航。无效选择不清空当前焦点。
- web/theory-showcase.js 同城预览采用路线碳排标签与共用指标格式化，异常费用、不完整碳排不比较，低于显示精度的差异不写为多零。未改服务端权重、模型或排序。
- 隔离 DATA_DIR，python -m pytest tests/test_live_preview_20261220.py tests/test_profile_sync_1220.py tests/test_trace_profile_jev.py tests/test_metrics_ready1220.py -q --tb=short --disable-warnings，35 通过。临时库同账号同会话费用、时间、费用单轴依次选 30、10、30 分钟，1 分钟不可选路线始终排除。合成路线通过真实 TravelHarness，非线上出行。
- NODE_PATH 使用 Codex 自带依赖，PW_CHANNEL=msedge。node tests/staged_ux_studio_ui_20261218.cjs 通过，切换减碳预设后标题、焦点、推荐、导航、渲染接口接收的索引一致，覆盖过期、重复、不可选、负费用、部分碳排，360/390/768/1366 宽度复核。node tests/metrics_ready1220.cjs 16 组、node tests/intercity_form_ui_20261206.cjs、node tests/map_basemap_gate_20261115.cjs 8 项均通过。地图使用替身，未验证高德线上响应，后端与前端分开测试，未验证真实账号跨设备同步。
- 仅本地，未发布或重启。备份 .dev-run/focus1220。后续核对真实历史消息回放及已确认路线与临时排序同时显示时的说明。
