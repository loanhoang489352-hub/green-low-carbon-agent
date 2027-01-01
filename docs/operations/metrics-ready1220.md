# 2026-12-20 出行数据与验收补查
[本轮设计](../design/metrics-ready1220.md) · [体验与原方案](../design/green-agent-codex-experience-20261220.md) · [前序交接](green-agent-codex-experience-20261220.md)
近期项目会话有五项要求，未确认输入渠道。出行比较的卡片与地图空白、布尔值误作零，费用可能为 NaN。修复 web/travel-map.js 与 web/index.html，共享数值格式化，保留有效零。未改正文、报告门禁和排序。scripts/publish_revisions1220.py 拆出 http_ok，综合结果还要求 running 和 local_ready 为真，verify 失败退出 1。历史归档未改。
- node tests/metrics_ready1220.cjs 16 组通过。node tests/map_basemap_gate_20261115.cjs 首次缺 playwright，NODE_PATH 指向已有 Codex runtime 的 dependencies/node/node_modules 后 8 项通过，模拟地图 SDK，不验证真实地图服务。
- python -B tests/test_metrics_ready1220.py 通过。回放 revisions1220 两份归档，首次 HTTP 成功但就绪假判为失败，复测通过，另测空、异常、缺状态和停止。未定位就绪抖动原因。
- Jev 已有执行与采纳分离，完整故障矩阵待复核。阶段未知、偏好与可行性冲突的端到端证据待核。计划保存和恢复已有，完整画像隔离、真实长阻塞取消及真实规模检索仍有缺口。未核实动态引用前不删冗余代码。未部署、重启、提交或新增依赖。备份见设计。
