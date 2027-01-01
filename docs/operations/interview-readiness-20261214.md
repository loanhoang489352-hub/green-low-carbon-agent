# AI 应用开发面试项目评估（2026-12-14）

按实习、校招和初级应用开发主项目评估，未指定岗位说明。仅核查本地代码、测试断言和历史记录，未改业务、配置或数据，未运行测试、复测公网或部署。本次只新增此记录并更新项目记忆。

- [跨城设计](../design/semantic-replan-trip-20261213.md)和[验收](semantic-replan-trip-20261213.md)可与 src/agent/travel/strategies.py、handler.py 和 tests/test_semantic_trip_20261213.py 对读。合并重合组合后，仅当有多个可用比较目标时才尝试模型重选，越界保留原顺序。地图预算调整前后两组交通分段估值覆盖从各 3/7 到各 7/7，是特定行程复测，不能证明模型重选的平均收益。
- [本地受理实验](admission-performance-20261213.md)两轮各 64/200 到两轮各 200/200 为合成首发 HTTP 202，未含真实模型与地图并发。[家庭规划合成检查](thesis-dynamic-20261213.md)中 12 组改写未更新，保留为输入鲁棒性反例。
- 检查命令包括 Get-Content、rg -n 'compare\.replan|travel\.return' src、git status --short -- src/agent/travel/strategies.py tests/real_account_travel_e2e_20261212.cjs 和 git log -1 --oneline。两文件当时均未跟踪。README 的 254+ 测试和星级自评不足以说明最新可复现范围。未检查远端。

建议现在开始投递。展示前核对脱敏版本和复现入口，按实际个人贡献讲解。后续可在相同冻结候选上对照固定顺序与模型重选，独立记录有效备选率、用户约束满足率、延迟和调用成本，尚未实施。
