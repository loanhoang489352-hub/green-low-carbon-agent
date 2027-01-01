# Green Agent 论文创新驱动与 Antigravity 级四支柱优化实施记录

日期：2026-12-17  
依据设计：[thesis-antigravity-upgrade-20261217.md](../design/thesis-antigravity-upgrade-20261217.md)（用户于 2026-12-17 00:24 批准 D1–D5 全部方案）。  
交付状态：**三期优化（四大支柱 + 论文自动消融基准）本地已全部实现并隔离验证通过；按 D5 约定暂未部署上线（生产仍运行受管 `20261213-104055-8aed00`，监督器加载预算 2/3 未触动，`data-prod` / 域名 / 隧道 / 8001 均未改动）。**

---

## 1. 实际改动与文件清单（含 SHA-256 前 16 位）

### 新增核心模块（9 个运行模块 + 2 个评测/测试文件）
1. `src/user_profile/belief_ledger.py` (`5ae806ef539a9102`) — 四元作用域信念事件账本（`objective_fact` $F$ / `baseline_habit` $B_0$ / `scoped_constraint` $C(\sigma)$ / `soft_preference` $W$），支持 `single_turn` / `date_bounded` / `context_conditional` / `standing` 生命周期、显式撤销链与 RQ1 七臂策略对照。
2. `src/user_profile/belief_extractor.py` (`ea10d34e356a3e36`) — 混合语义提取器（组合式中文 Fast Path + 可选受控 JSON LLM 兜底 + 原文 `evidence_span` 锚点校验 + 反污染守卫 + 模糊短拒绝防永久化）。
3. `src/agent/decision/__init__.py` (`9c438f48e6ff9061`)、`src/agent/decision/scorer.py` (`c467c2166d9dfbda`) — 跨领域可解释多属性效用引擎 $S(a\mid W)$（`cost/carbon/comfort/effort` + 持续行为摩擦度 + 未量化单列不按 0 处理 + 出行个性化权重/个人步行上限/作用域模式过滤 + `rule_v1`/`equal_weight`/`utility_v2` 三模式）。
4. `src/agent/decision/exposure_ledger.py` (`51ae36d725bc005b`) — `ExposureChoiceLedger`，分离记录全候选、排除理由、展示 Top-K、过期恢复项与独立选择。
5. `src/agent/behavior_closure.py` (`a71a0e2af07d4087`) — 打破知行鸿沟闭环引擎：五阶段首位功能支架（10/10 差异 + 修正行动阶段为排障）、If-Then 执行意图生成器、6 类障碍算法级适配、Beta-Bernoulli 条件完成率自适应难度阶梯（无机会/未回复不计失败）。
6. `src/agent/skill_router.py` (`44699c239b66e6c2`) — Antigravity 风格渐进式技能与最小工具子集路由器（支持多域复合任务检测）。
7. `src/agent/subagent_runner.py` (`fbb997b695dbf489`) — 通用有界只读并行子代理协调器（并发限流、超时、取消、单任务故障隔离）。
8. `src/agent/runtime_v2.py` (`6beaaf58d97946d1`) — 统一 `AgentRuntimeV2`（Perceive → Route → Parallel Act → 4-Gate Verify → Tool-Capable Repair）与多日行程局部依赖重算 `local_dependency_recompute`。
9. `tests/test_thesis_antigravity_upgrade_20261217.py` — 15 项四支柱端到端隔离专项测试。
10. `docs/research/thesis-upgrade-20261217/run_benchmarks.py`、[results.json](../research/thesis-upgrade-20261217/results.json)、[tables_ch5.md](../research/thesis-upgrade-20261217/tables_ch5.md) — 论文第 5 章三张主表自动消融基准与结果归档。

### 增量升级既有模块（14 个运行文件 + 3 个按 D2 同步更新的测试文件）
- `src/user_profile/conversation_facts.py` (`0dbe1669ca3e3066`) — 扩展组合式口语偏好解析（12/12 冻结诊断句通过，反例 0 误写）。
- `src/user_profile/personalized_recommender.py` (`d3b9df41225377f0`) — 激活 `_compute_category_weight()`、收入/家庭难度调整，五阶段策略重构，新增 `generate_stage_suggestions()` 实现首位支架 10/10 分化。
- `src/agent/energy/models.py` (`bb26fd561bf06f85`)、`constraint_application.py` (`7664d5eda3825cf5`)、`planner.py` (`1df0631d15b98cd0`)、`handler.py` (`52e1a598b3e8b28a`) — 接入四元信念、多属性效用排序 `utility_v2`（保留 `rule_v1` 消融开关）、北京市发改委 2026 公开电价敏感性配置、`ActionClosureEngine` 首位支架、`ExposureChoiceLedger` 与真实受控 `revise()`；修复 `datetime.utcnow()` 弃用警告及零额外画像读取。
- `src/agent/energy/weekly.py` (`750b23ef55ebcb34`)、`tracker.py` (`eaae5fbdced20499`) — 扩展 `temporary_barrier`、`no_opportunity`、`barrier_adaptation()` 与非惩罚性弹性周坚持度 `get_elastic_adherence()`。
- `src/agent/travel/route_handler.py` (`290f1bb7e3975616`)、`src/agent/tools/extended.py` (`c277e79545af7059`) — 接入出行作用域信念、个性化权重、个人步行上限、`ExposureChoiceLedger` 与出行执行意图支架。
- `src/agent/tool_dispatcher.py` (`b7e00852843b34cc`)、`src/agent/reflector.py` (`a7ac15ee90fad63b`) — 多工具调用自动并行扇出，反思器支持 `incomplete` 时获准工具补查（Verify → Repair）。
- `src/agent/core.py` (`5258103b6d013e20`)、`src/llm/client.py` (`9f139ad3ef59c9f2`) — ReAct 接入渐进式技能路由；普通聊天补齐 `SessionStateStore` 与行动支架指引；统一 post-turn 记忆整合触发边界。
- 按 D2 同步更新 3 处旧舒适硬删测试：`tests/test_energy_preference_20261216.py`（检查软舒适将调温移出前三项）、`tests/test_energy_fast_response.py`（区分 `already_doing` 硬排除与软舒适移出前三项）、`tests/test_household_constraints_loop30.py`（显式固定 `GREEN_AGENT_RANKING_MODE=rule_v1` 保护旧对照臂契约）。

---

## 2. 测试命令与验证结果

Python `3.14.3`、pytest `9.1.1`，全部在隔离临时目录运行：
1. `.venv\Scripts\python.exe -m pytest tests/test_thesis_antigravity_upgrade_20261217.py -v` → **15 passed, 0 failed** (1.79s)。
2. `.venv\Scripts\python.exe -m pytest tests/test_thesis_antigravity_upgrade_20261217.py tests/test_energy_preference_20261216.py tests/test_household_constraints_loop30.py tests/test_energy_fast_response.py -q` → **103 passed, 0 failed** (66.62s)。
3. 第一批其余 9 个领域/偏好/ReAct 套件（`test_energy_context_20261216`、`test_tool_observation_20261216`、`test_profile_personalization_20261206`、`test_energy_weekly`、`test_energy_planner`、`test_route_handler_loop13`、`test_p6s17_react_agent`、`test_energy_handler_loop12`、`test_energy_personalization`）→ **153 passed, 0 failed**。
4. 第二批 11 个现代跨领域套件（`test_central_loop_20261213`、`test_domain_actions_20261213`、`test_semantic_trip_20261213`、`test_observation_planning_20261213`、`test_react_visible_steps_20261211`、`test_session_state_20261212`、`test_profile_contextual_family_20261209`、`test_profile_energy_shorttrip_20261209`、`test_energy_plan_scaling`、`test_jev_energy_ranking`、`test_llm_reasoner`）→ **160 passed, 0 failed**。（同批附带跑了 10 月旧套件 `test_step6_e2e.py`，其中 7 项因既有旧断言要求输出 `"方案 ID"` 与真实在线 LLM Key 失败，属既有基线差异，非本轮回归。）
5. **去重合计现代与新增测试：`416 passed, 0 failed`**。
6. 论文基准：`.venv\Scripts\python.exe -B -X utf8 docs/research/thesis-upgrade-20261217/run_benchmarks.py` → 退出码 0，结果归档于 [results.json](../research/thesis-upgrade-20261217/results.json) 与 [tables_ch5.md](../research/thesis-upgrade-20261217/tables_ch5.md)。

---

## 3. 回退方式、限制与下一步

- **无损回退**：
  - 行为开关回退：设置 `GREEN_AGENT_RANKING_MODE=rule_v1`、`GREEN_AGENT_BEHAVIOR_CLOSURE=shadow`、`GREEN_AGENT_PROGRESSIVE_SKILLS=false` 即可零代码退回既有规则基线。
  - 文件级回退：14 个修改前的原件均已完整备份于 `.dev-run/thesis-upgrade-20261217/original/`，未覆盖用户任何其他未提交改动。
- **当前限制**：
  - 本轮为离线隔离与机制验证，未调用线上真实大模型/高德公网接口，未招募真人受试者验证独立选择与长期执行率，不宣称已实测提升实际减排量。
  - 既有确认的 0 调用旧模块（如 `src/agent/planner/`、`rag/graphrag.py`）本轮暂予保留未硬删，以免影响未涵盖的旧测试导入；可在发布前单独清理。
- **下一步建议**：
  1. 将 [tables_ch5.md](../research/thesis-upgrade-20261217/tables_ch5.md) 的三张主表与四元信念/多属性效用形式化模型同步修订进论文第 3–5 章（可继续协助逐章实改）。
  2. 如需上线至 `greenagent.top`：先执行受管监督器加载预算维护（当前 2/3），随后制作限定候选、做 19 库在线备份、受管发布并用隔离账号端到端验收。
  3. 如需在论文中提出消费者真实选择或行为持续结论，可直接使用已落库的 `ExposureChoiceLedger` 搭建中性独立选择问卷页并按伦理流程采集真人样本。
