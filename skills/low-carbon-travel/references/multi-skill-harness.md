# 多 Skill 编排与 Harness 稳定性合同（2026-12-17）

绿色低碳出行运行时默认通过 `TravelHarness`（`src/agent/travel/harness.py`）编排 7 个专用子 Skill（`src/agent/travel/skills/`），并由确定性 6 门禁外壳保证效果稳定性：

1. `travel_intent_intake`（critical）：需求解析（点到点 / 多日行程 / 局部单日重算）、任务绑定与四元作用域信念投影。
2. `travel_route_acquisition`（critical）：点到点实况路线与天气取证（保留 `RouteHandler` 5 阶段 `run_domain` 与预算契约）。
3. `travel_itinerary_orchestrator`（critical）：多日行程、有界只读子代理及局部依赖重算。
4. `travel_carbon_audit`（enrichment）：确定性碳排因子与边界诚实性审计（禁止非零排放机动方式缺失填 0）。
5. `travel_preference_ranker`（enrichment）：在合格池上应用多属性偏好效用与作用域过滤，留存独立曝光账本。
6. `travel_behavior_closure`（enrichment）：五阶段 TTM×TPB 出行行为支架与 If-Then 执行意图卡。
7. `travel_delivery_presenter`（critical）：统一载荷装配与 `travel_harness` 审计回执。

## Harness 6 门禁与有界自愈

- `G1_evidence_integrity`、`G2_weather_and_scope_safety`、`G3_carbon_boundary_honesty`、`G4_privacy_and_ownership`、`G5_ranking_consistency`、`G6_delivery_completeness`。
- 最多执行 2 轮确定性自愈（仅基于已核验观测重选合格推荐、清理非法 0 碳排、补齐行为支架），严禁编造外部路线或数值。
- 非关键 `enrichment` Skill 发生异常时由隔离沙箱降级并记录至 `degraded_skills`，不中断核心出行交付；环境变量 `GREEN_AGENT_TRAVEL_HARNESS=0` 可秒级回退至直连路径。
