# 绿色低碳出行多 Skill 编排与 Harness 外壳稳定架构设计方案（2026-12-17）

## 1. 目标与背景

用户提出：**将绿色低碳出行改造为多 Skill 编排模型，并以 Harness 外壳保证效果稳定性**。

通过只读审计 `src/agent/core.py`、`src/agent/travel/{handler,route_handler,plan_check,itinerary_plan_check,evidence_subagents}.py`、`src/agent/domain_execution.py`、`src/agent/skill_router.py` 及 `skills/low-carbon-travel/SKILL.md`，当前架构存在三类结构性限制：
1. **单体耦合**：点到点出行与多日行程逻辑集中在 `handler.py`（75KB）和 `route_handler.py`（30KB）两大单体处理器内，需求解析、路线取证、碳排审计、偏好排序、行为脚手架与交付渲染未解耦为可独立测试、可组合、可降级的专用 Skill。
2. **缺乏统一编排与局部降级边界**：`core.py:_handle_travel_planning` 仅按 `request.kind` 做硬编码二选一分发，非关键增强能力（碳排审计标注、偏好重排、行为脚手架）若发生异常缺少隔离沙箱与显式降级回执。
3. **跨技能端到端稳定性守卫分散**：`check_plan`、`check_itinerary`、天气安全、短距步行守卫、四元作用域排除约束与碳排边界诚实性散落在不同模块，缺少统一的 **Pre-Flight 准入 → DAG 多 Skill 执行 → 6 门禁确定性验收 → 有界自愈修复（Verify→Repair）→ 审计回执** Harness 外壳。

---

## 2. 总体架构：多 Skill DAG 编排 + 确定性 Harness 外壳

```mermaid
flowchart TB
  REQ[用户出行请求 / RunContext] --> PF[Harness Pre-Flight 准入<br/>身份归属 · 取消检查 · 时间/工具预算]
  PF --> PLAN[TravelSkillPlanner<br/>按请求类型动态编排最小 Skill DAG]
  PLAN --> S1[Skill 1: travel_intent_intake<br/>需求解析 · 信念作用域投影 · 槽位绑定]
  S1 -->|点到点| S2[Skill 2: travel_route_acquisition<br/>实况路线与天气取证 · 保留5阶段 run_domain]
  S1 -->|多日/局部重算| S3[Skill 3: travel_itinerary_orchestrator<br/>多日行程 · 有界子代理 · 局部依赖重算]
  S2 --> S4[Skill 4: travel_carbon_audit<br/>碳排边界/因子版本/可比性确定性审计]
  S3 --> S4
  S4 --> S5[Skill 5: travel_preference_ranker<br/>多属性效用排序 · 天气/短距/作用域过滤 · 曝光账本]
  S5 --> S6[Skill 6: travel_behavior_closure<br/>TTM×TPB 阶段支架 · If-Then 出行执行意图卡]
  S4 -->|多日| S6
  S6 --> S7[Skill 7: travel_delivery_presenter<br/>安全快照投影 · 未核验披露 · 最终消息装配]
  S7 --> VER[HarnessVerifier 6 门禁确定性验收<br/>G1证据 · G2天气/作用域 · G3碳排边界<br/>G4隐私归属 · G5排序一致 · G6交付完整]
  VER -->|全部通过| OUT[交付 EnhancedAgentResponse + travel_harness 审计回执]
  VER -->|可修复违规| REP[HarnessRepair 有界确定性自愈 ≤2轮<br/>仅基于已核验观测重选/清理，绝不编造数据]
  REP --> VER
  VER -->|不可修复/超限| SAFE[安全降级与透明标注输出]
```

---

## 3. 七个专用 Travel Skill 契约设计（`src/agent/travel/skills/`）

每个 Skill 继承统一的 `TravelSkill` 协议（`src/agent/travel/skills/base.py`），声明：`name`、`version`、`role`（`critical` / `enrichment`）、`capabilities`、`idempotent`、`can_run(ctx)` 与 `run(ctx) -> SkillOutcome`：

| 编号 | Skill 名称 | 角色等级 | 职责与隔离边界 | 失败策略 |
|---|---|---|---|---|
| S1 | `travel_intent_intake` | `critical` | 解析 `route` / `itinerary` / `local_replan`，加载会话状态与 `ScopedBeliefStore` 有效约束投影（含天气/短期排除方式/长期偏好） | 失败即安全中止，不盲目调用外部地图 |
| S2 | `travel_route_acquisition` | `critical` | 封装既有 `RouteHandler`（通过 `run_domain` 完整保留 5 阶段与 `tool_calls == 1` 契约），执行点到点地图与天气取证 | 保留既有错误码（缺定位/限流/不可用），绝不伪造路线 |
| S3 | `travel_itinerary_orchestrator` | `critical` | 封装既有 `ItineraryHandler`（含 `EvidenceDispatcher` 只读子代理）及 `local_dependency_recompute`（单日条件变更时仅重算受影响路段） | 保持未核验地点与未查路段诚实披露 |
| S4 | `travel_carbon_audit` | `enrichment` | 确定性零模型审计：检查因子版本/核算边界/单位，拦截缺失碳排被填为 `0` 或跨边界虚构减排差值，产出 `carbon_audit` 回执 | 异常隔离并记入 `degraded_skills`，不中断核心路线交付 |
| S5 | `travel_preference_ranker` | `enrichment` | 在合格候选池上应用个性化多属性效用权重（`utility_v2`）、天气安全与作用域排除约束，并将完整候选池与位序写入 `ExposureChoiceLedger` | 异常时安全回退至已核验原始顺序并留痕 |
| S6 | `travel_behavior_closure` | `enrichment` | 基于用户行为阶段生成出行专属 5 阶段脚手架与 `If-Then` 执行意图卡（触发时机 / 低碳微行动 / 降雨或赶时间替补方案） | 异常时由 Harness 自愈门禁 G6 补齐保底支架 |
| S7 | `travel_delivery_presenter` | `critical` | 组装/同步最终文本与 `tool_result`、执行隐私与展示快照守卫、写入结构化 `personalization_info["travel_harness"]` 回执 | 确保响应结构与契约完整 |

---

## 4. Harness 外壳六项确定性稳定性保障（`src/agent/travel/harness.py`）

1. **Pre-Flight 准入栅栏**：核查 `RunContext` 归属（`user_id`、`conversation_id`）、协作式取消信号（`cancel_event`）及剩余预算。
2. **受控 DAG 编排器（`TravelSkillPlanner`）**：按请求类型生成最小 Skill 序列；若允许模型提供编排建议，仅限白名单内 Skill 且强制锁定 `travel_carbon_audit` 与 `HarnessVerifier` 不可跳过。
3. **单 Skill 隔离执行沙箱**：逐 Skill 计时、异常捕获、`critical` 失败熔断 vs `enrichment` 优雅降级（记录 `degraded_skills`），每步向 `Trace` 写入真实公开步骤（驱动前端 Codex 时间轴）。
4. **6 门禁确定性验收器（`TravelHarnessVerifier`）**：
   - `G1_evidence_integrity`：复用 `check_plan`（点到点）与 `check_itinerary`（多日行程），拒绝未核验/衍生不完整方案冒充推荐。
   - `G2_weather_and_scope_safety`：恶劣天气（`cycling_ok is False` 或雨雪雷暴码）禁推骑行/步行；`<= 0.5km` 步行可达时禁推骑行；`ScopedBeliefStore.excluded_targets` 中的排除方式禁推。
   - `G3_carbon_boundary_honesty`：未知/缺失碳排不得为虚假 `0`，不可比边界不得输出误导性减排差值。
   - `G4_privacy_and_ownership`：保障账户/会话归属一致，防止私有精确定位泄漏至公开摘要。
   - `G5_ranking_consistency`：推荐项必须位于合格候选池且为合格池内最高分（允许 `1e-9` 浮点容差）。
   - `G6_delivery_completeness`：消息非空、`intent == 'travel_planning'`、可行动路线附带行为支架。
5. **有界确定性自愈闭环（`TravelHarnessRepair`，上限 2 轮）**：
   - 发现 `G1/G2/G3/G5/G6` 可修复违规时，仅基于**已核验的现有观测**执行确定性修复（例如将违规雨天骑行或被用户排除的方式重选为合格池内最高分方案、若无合格方案则撤销推荐并诚实说明、剥离非法 `0` 碳排、补齐行为意图卡、同步更新正文推荐行），再重新跑满全部 6 道门禁。
   - 严禁在自愈阶段编造新路线、距离或碳排数字。
6. **版本兼容与秒级回退开关**：
   - `core.py:_handle_travel_planning` 默认通过 `TravelHarness` 编排执行（`GREEN_AGENT_TRAVEL_HARNESS=1`）；设为 `0` 时瞬间回退至原有直接分派路径，零数据迁移风险。
   - 保留 `RouteHandler` 5 阶段 `run_domain`、`tool_calls == 1`、`domain_execution`、`conversation_commit` 与全部既有测试契约。

---

## 5. 修改范围、验证计划与回退方案

### 5.1 新增与修改文件
- 新增 `src/agent/travel/skills/__init__.py`、`base.py`、`registry.py`、`catalog.py`（7 个专用 TravelSkill 实现与注册表）
- 新增 `src/agent/travel/harness.py`（`TravelSkillPlanner`、`TravelHarnessVerifier`、`TravelHarnessRepair`、`TravelHarness`、`HarnessReport`）
- 修改 `src/agent/core.py`（`_handle_travel_planning` 接入 `TravelHarness`，保留 `GREEN_AGENT_TRAVEL_HARNESS=0` 逃生开关）
- 修改 `src/agent/skill_router.py`（将多 Skill 出行能力清单接入渐进披露路由器）
- 新增 `skills/low-carbon-travel/references/multi-skill-harness.md` 并同步更新 `skills/low-carbon-travel/SKILL.md` 架构说明（保持宿主真实路径与文档一致）
- 新增 `tests/test_travel_multiskill_harness_20261217.py`（覆盖多 Skill DAG 编排、6 门禁拦截、故障注入/混沌稳定性、自愈闭环、局部重算、隐私隔离与 kill-switch 回退）

### 5.2 验证标准
1. 新专项测试 `tests/test_travel_multiskill_harness_20261217.py` 全部通过（含混沌故障注入：单 enrichment Skill 抛异常不崩盘、雨天推荐骑行自动自愈、用户作用域排除方式被强推自动自愈、低分推荐被纠正、缺失碳排被误填 0 自动清理、超预算/取消及时熔断、局部单日重算零重复酒店查询）。
2. 全量既有出行与核心回归套件通过（`test_route_handler_loop13.py`、`test_travel_plan_check_20261130.py`、`test_travel_weather_safety.py`、`test_travel_carbon_evidence.py`、`test_travel_truthfulness.py`、`test_travel_intake.py`、`test_travel_turn_quality_20261212.py`、`test_itinerary_plan_check_20261209.py`、`test_thesis_antigravity_upgrade_20261217.py` 等）。
3. 冻结受管 release 候选并校验非目标文件 SHA 零漂移，19 库备份并上线至 `https://greenagent.top`，复核公网就绪与能力探针。

### 5.3 回退方案
- 运行时即时回退：设置 `GREEN_AGENT_TRAVEL_HARNESS=0` 即可绕过 Harness 恢复直连路由。
- 版本级回退：切回 `.public-run/release.json` 至上一版本 `20261217-225720-1e34cf` 并重启受管服务。
