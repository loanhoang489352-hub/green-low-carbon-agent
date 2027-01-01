# 绿色低碳出行多 Skill 编排与 Harness 稳定外壳实施与上线记录（2026-12-17）

- **对应设计文档**：`docs/design/travel-multiskill-harness-20261217.md`
- **当前状态**：**已实现、已隔离验证（146/146 通过）、已受管发布上线并公网核验通过**
- **线上受管版本**：`release_id = 20261217-232926-7d72b5`，`run_id = 6647ff9de7674147a8231928fe49ffdc`，公网地址 `https://greenagent.top`（同步包含四支柱优化、Codex 级流式 UI 与多 Skill 出行 Harness）
- **回退方式**：
  - 运行时秒级开关：`GREEN_AGENT_TRAVEL_HARNESS=0` 可绕过 Harness 直连原有处理器；
  - 版本级回退：切回 `.public-run/release.json` 至 `20261217-225720-1e34cf`（备份位于 `.dev-run/travel-harness-20261217/release.json.prev-20261217-225720-1e34cf`）。

---

## 一、实际改动清单（8 个受管运行时文件 + 1 个专项测试文件）

| 文件 | 变更内容 | 冻结候选 SHA256 |
|---|---|---|
| `src/agent/travel/skills/base.py`（新增） | 定义 `TravelSkill` 抽象契约、`SkillOutcome` 与 `TravelHarnessContext` 作用域上下文 | `a06241332a5ed7afb34f9c45b0a987d76a1ade0f1f3de2535653bea697de4550` |
| `src/agent/travel/skills/catalog.py`（新增） | 实现 7 个可组合专用出行 Skill：`travel_intent_intake`、`travel_route_acquisition`、`travel_itinerary_orchestrator`、`travel_carbon_audit`、`travel_preference_ranker`、`travel_behavior_closure`、`travel_delivery_presenter` | `f75e984c5fd3cf6c5ec96b6e2cfd8694e6f40d1bc3a49e5af657faaf3b97e2f0` |
| `src/agent/travel/skills/registry.py`（新增） | `TravelSkillRegistry` 与默认 7-Skill 注册表工厂 `default_travel_skill_registry` | `2698c832420b3e022e0e5a81364e5c448655a3c57321ac8cf797cabdaee5d731` |
| `src/agent/travel/skills/__init__.py`（新增） | 导出多 Skill 出行契约与注册表 | `5757f199a031bfa909431647b00ca996fcc555877beeffe813bed3c7160df347` |
| `src/agent/travel/harness.py`（新增） | 实现确定性 Harness 外壳：`TravelSkillPlanner`（锁定必选审计与交付门禁）、单 Skill 隔离沙箱（关键失败熔断 vs 增强优雅降级）、6 门禁确定性验收 `TravelHarnessVerifier`（G1–G6）、有界确定性自愈 `TravelHarnessRepair`（≤2 轮，严禁编造数据）、`HarnessReport` 回执及 `run_travel_with_harness` 薄入口 | `daa770592144cebe7d534b9b401d4f4326093ff1c93e31f6ee37447b62aa6ece` |
| `src/agent/core.py` | `_handle_travel_planning` 保持 10 行瘦委托（满足既有 `<30` 行架构守卫），统一通过 `run_travel_with_harness` 执行 | `ebb3f8fa1d578a184578ba21b8ffee31cbcf8e6a3e43bb2e07aef495a5fb3f37` |
| `src/agent/skill_router.py` | 渐进式披露路由器的 `low_carbon_travel` 元数据与指令更新为 7-Skill + 6 门禁 Harness 契约 | `6c44645a966da5ab4aa656f1822ae3cea40288ded517427a029cf72a765e31fe` |
| `skills/low-carbon-travel/references/multi-skill-harness.md`（新增） | 多 Skill 编排与 6 门禁稳定性合同文档 | `ece7894d0a19aab33a6ee75c66aba25c3418c4414cb4849c604f8f6187cb2672` |
| `tests/test_travel_multiskill_harness_20261217.py`（新增） | 12 项单元测试与混沌故障注入验证（不进生产包） | 测试文件 |

---

## 二、测试与混沌稳定性验证结果

- 命令：`.venv\Scripts\python.exe -m pytest -q tests\test_travel_multiskill_harness_20261217.py tests\test_route_handler_loop13.py tests\test_travel_plan_check_20261130.py tests\test_travel_weather_safety.py tests\test_travel_carbon_evidence.py tests\test_travel_truthfulness.py tests\test_travel_turn_quality_20261212.py tests\test_itinerary_plan_check_20261209.py tests\test_travel_intake.py tests\test_thesis_antigravity_upgrade_20261217.py`
- 结果：**`146 passed in 61.37s`（0 失败）**，其中：
  - `test_travel_multiskill_harness_20261217.py`：**12/12 通过**，覆盖 7-Skill DAG 规划与必选门禁锁定、大雨强推骑行自动自愈（重选地铁）、四元作用域排除骑行自动校准、≤0.5km 步行优先守卫、机动方式非法 `0 kg` 碳排自动剥离（G3）、低分推荐纠正（G5）、非关键增强 Skill 抛异常隔离降级 + G6 兜底支架自愈、全不合格池清理推荐、取消事件即时熔断、单日局部依赖重算零全量重查、以及 `GREEN_AGENT_TRAVEL_HARNESS=0` 逃生开关。
  - `test_route_handler_loop13.py`：**48/48 通过**，证明保留了原有 5 阶段 `run_domain`、`tool_calls == 1`、单次对话落库与 `core.py` 瘦入口约束。

---

## 三、受管发布与公网核验

- **19 个生产数据库在线备份与校验**：`d:\green-agent\data-prod\.maintenance-backups\pre-travel-harness-20261217-232926`（19/19 `PRAGMA quick_check == ok`，切换前 `stream_runs` 活跃/排队数 `0`）。
- **冻结候选核验**：`20261217-232926-7d72b5` 共 623 文件，**615 个非目标文件 SHA256 与基线 `20261217-225720-1e34cf` 完全一致**，`manifest_sha256 = 686f2d94f39303e0df60501c55af8b24547efdd2c3529090501fbf0d07f8bc66`；离线冻结包导入预检 `FROZEN_HARNESS_PREFLIGHT_OK 7`。
- **线上核验回执**（`.dev-run/travel-harness-20261217/live_verification_receipt.json`）：
  - `public_server.py status`：`release_id=20261217-232926-7d72b5`，`run_id=6647ff9de7674147a8231928fe49ffdc`，`status=running`，`supervisor_alive=true`，`local_ready=true`，`public_url=https://greenagent.top`，`restarts={server:0, tunnel:0}`。
  - 本机 `127.0.0.1:8001` 与公网 `https://greenagent.top` 的 `/api/ready`、`/`、`/codex-ui.css?v=20261217.1`、`/codex-stream.js?v=20261217.1`、`/stream-client.js?v=20261217.1` 全部 `200` 且 SHA256 100% 匹配。

---

## 四、限制与后续方向

- 当前多 Skill 执行仍在宿主同一进程内通过隔离沙箱与 `RunContext` 预算栅栏运行，尚未引入 OS 级子进程沙箱；公网真实账号完整跨城多日行程（含真实高德 + DeepSeek Key 9 轮交付）需后续在授权测试账号上补充端到端线上实测。
- 未来可按同一 Harness 契约将家庭节能、政策检索等其他领域也纳入统一多 Skill DAG 与 6 门禁外壳管理。
