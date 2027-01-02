# 行程连续性、记忆边界、上下文预算、渐进式 Agent Skills 与技能市场本地实施记录

- **日期**：2027-01-01
- **状态**：本地已实现并通过隔离验收，**未提交（no git commit/push）、未发布上线（no deploy）**；生产环境、真实用户数据与外部付费接口零触碰。
- **设计依据**：[continuity-skills-20270101.md](../design/continuity-skills-20270101.md)

## 一、分工与协作情况

本轮由 Antigravity 唯一集成负责人接手上一任 Codex 工作者（`ctx_5b66cabc130a`）已完成的第一批成果并独占公共 `core.py`、公共契约与最终集成，全程未启动任何 Codex 子代理：

1. **主集成负责人（Antigravity）**：
   - 审计第一批基线并补齐 `CE-1.1`（跨城锚点漂移失效守卫）与 `CE-2.3`（试用/示例/fixture 防落库）反例及测试；
   - 独立完成 Track 2A（统一最小任务投影、分域画像选择含 `energy -> home_energy` 别名、全链路请求 Token 预算守卫）与 Track 2B（`low-carbon-travel` 三阶段渐进式披露试点、校验和/版本强绑定、单飞去重、`allow_implicit_invocation` / `allowed-tools` / 脚本执行边界拦截）；
   - 执行全量 24 组隔离 Python 回归、4 视口 Playwright 复测与文档归档。
2. **只读调研子代理（Antigravity `research` × 2）**：并行审计技能市场后端门禁、运行时加载、前端市场结构、画像分域与模型调用入口。
3. **Track 2C 独立子线（Antigravity `self` · `Skill Market State & UI Engineer`）**：在互不重叠文件集合内完成技能市场真实生效状态对齐、同名内置/扩展独立卡片、`admission_rejected` 拒载治理、只读指导与可执行逐项授权分离及 3 流程 UI 优化与专项验证。

## 二、完整文件清单、备份基线与安全恢复方式

### 1. 修改文件（共 27 份，原件均已完整备份于 `.dev-run/continuity-skills-20270101-local/before/` 与 `before.json`）

**第一批（行程、记忆、画像与市场安全）**：
- `src/agent/domain_execution.py`
- `src/agent/routing/task_context.py`（本轮补充统一最小任务投影 `minimal_task_projection` 与 `plan_state` 扩展）
- `src/agent/travel/handler.py`
- `src/agent/travel/itinerary.py`（本轮补充 `CE-1.1` 跨城锚点漂移下游无显式城市站点及旧路段/接驳失效守卫）
- `src/agent/travel/itinerary_plan_check.py`
- `src/agent/travel/selection.py`
- `src/agent/turn_runtime.py`
- `src/memory/archive_search.py`
- `src/memory/codex_memory.py`
- `src/memory/consolidation.py`
- `src/memory/structured.py`
- `src/user_profile/conversation_facts.py`（本轮补充 `CE-2.3` 试用/沙箱/演示/fixture 过滤）
- `src/user_profile/domain_mining.py`
- `src/user_profile/graph_store.py`

**第二批（上下文预算、渐进式 Agent Skills 与技能市场前后端）**：
- `src/agent/context_budget.py`（新增 `estimate_request_tokens` 与 `guard_model_request` 最终请求预算守卫）
- `src/agent/core.py`（接入分域画像 `profile_memory_context(profile, domain=...)`、单飞去重 `injected_keys`、`strict_allowed_tools` 透传与 `guard_model_request`）
- `src/agent/skill_router.py`（三阶段渐进式披露、审核门禁与校验和/版本强绑定、单飞去重、`allow_implicit_invocation`/`allowed-tools` 执行）
- `src/agent/tool_dispatcher.py`（`dispatch_tool_call` 与 `_run_react_loop_impl` 前置 `allowed_tools` / `strict_allowed_tools` 与未授权脚本拦截）
- `src/user_profile/domains.py`（新增 `DOMAIN_ALIASES` 支持 `energy -> home_energy` 并按业务域裁剪画像）
- `src/skill_market/catalog.py`（`gate="approved"` 标注、同名内置/扩展拆分为独立条目、暴露真实生效态字段）
- `src/skill_market/installer.py`（对账 `applied` 拒载结果，拒载/错误不落库 `enabled=True`，新增 `rollback`）
- `src/skill_market/loader.py`（细化 `admission_rejected` 原因与空注册 `registration_empty` / `effective_active=False`）
- `src/server/routers/skills.py`（透传真实生效状态与错误原因，新增 `POST /api/skills/rollback`，拦截内置技能切换）
- `web/index.html`（`#skills-tab` 增设「发现 / 场景方案 / 我的技能」三视图切换，保留全部既有 ID 与事件契约）
- `web/skills.js`（同名独立卡、HTTP 200 `admission_rejected`/空体不误报、异常包禁试与重试/回退/移除、只读与可执行逐项授权及受限态、试用沙箱隔离）
- `web/codex-ui.css`（市场视图标签、状态/受限徽章、错误横幅、权限勾选列表、零横向溢出与移动端 `>=44px` 触控热区）
- `docs/PROJECT_MEMORY.md`（更新索引）

### 2. 新增文件（共 8 份）
- `src/agent/travel/operation.py`
- `tests/test_task_operation_20270101.py`
- `tests/test_travel_continuity_20270101.py`
- `tests/test_memory_correction_20270101.py`
- `tests/test_context_budget_20270101.py`
- `tests/test_progressive_skills_20270101.py`
- `tests/test_skill_market_state_20270101.py`
- `tests/market_safety_20270101.cjs`
- `docs/operations/continuity-skills-20270101.md`（本实施记录）

### 3. 安全恢复方式（严禁 `git reset` / `git clean`）
1. 对照 `.dev-run/continuity-skills-20270101-local/before.json` 核验当前工作树文件哈希，确认无额外人工编辑；
2. 逐个从 `.dev-run/continuity-skills-20270101-local/before/<relpath>` 覆盖恢复上述 27 份已修改文件；
3. 移出上述 9 份本次新增文件即可完整回退至任务前脏工作树基线。

## 三、第一批 + 第二批改造前后对照与反例/红线逐项核对

### 1. 独立评审 9 个反例（CE-1.1 ~ CE-3.3）核对结果
| 编号 | 反例要求 | 验证结果 | 对应测试 |
|---|---|---|---|
| CE-1.1 | 单站/单日修改触发跨城锚点漂移：显式城市前序站冻结不重查，旧锚点路段与接驳标脏失效（不复用旧碳排），下游依赖旧城市偏置的同名站失效重校/澄清不卡死 | **通过** | `test_travel_continuity_20270101.py::test_ce_1_1_cross_city_anchor_drift_freezes_prior_and_invalidates_downstream` |
| CE-1.2 | 零候选恢复期慢查询晚到 + 超时重试：单调版本 + CAS/幂等拦截，不覆写已解析站点、不回退版本、不触发额外地图调用 | **通过** | `test_travel_continuity_20270101.py::test_ce_1_2_late_slow_query_and_retry_cannot_overwrite_resolved_stop`、`test_task_operation_20270101.py` |
| CE-1.3 | 澄清期无关插话零副作用；显式切新行程解绑旧租约不混拼旧站点；双用户并发回调校验主体零串台 | **通过** | `test_travel_continuity_20270101.py::test_ce_1_3_clarify_interjection_new_trip_switch_and_cross_user_isolation` |
| CE-2.1 | 显式遗忘/撤回或否定纠正后，撤回前旧巩固批次重试与跨重启召回均不复活，且保留独立表单/来源事实 | **通过** | `test_memory_correction_20270101.py::test_retraction_survives_both_consolidators_old_batch_and_restart`、`test_withdrawal_keeps_new_independent_form_and_structured_fact`、`test_stale_async_rollup_is_rejected` |
| CE-2.2 | 否定句与混合语句分句纠正不留旧脏事实 | **通过** | `test_memory_correction_20270101.py::test_negation_never_affirms_an_unrelated_mode_and_retracts_exact_match`、`test_household_negation_is_scoped_to_its_object` |
| CE-2.3 | 试用/Skill/Fixture 示例零落库；跨用户缓存/召回/画像严格绑定主体零泄露 | **通过** | `test_memory_correction_20270101.py::test_ce_2_3_trial_fixture_zero_persistence_and_cross_user_recall_isolation`、`market_safety_20270101.cjs` |
| CE-3.1 | 统一最小任务投影 + 分域画像选择（travel 不注入家庭人口/面积，兼容 energy 别名）+ 最终请求（含 tools/system/ContextPack/history）Token 预算守卫保活任务与技能硬约束 | **通过** | `test_context_budget_20270101.py`（3/3） |
| CE-3.2 | 三阶段渐进式 Skill 披露（Tier 1 元数据 -> Tier 2 正文 -> Tier 3 分支 references）；未审包永不入运行时；单飞去重不重复注入；`allow_implicit_invocation=False` 拦截隐式触发；撤销审核/篡改校验和即阻断 | **通过** | `test_progressive_skills_20270101.py`（前 3 项） |
| CE-3.3 | `allowed-tools` 与未授权脚本执行边界在 `dispatch_tool_call` 与 `run_react_loop`（含 `discover_tools` 禁绕过）全入口一致执行 | **通过** | `test_progressive_skills_20270101.py::test_ce_3_3_allowed_tools_and_script_execution_guard_enforced_in_dispatcher` |

### 2. 四条放行红线核对结果
1. **保护审核门禁**：未修改 `src/skill_market/quality.py`、`manifest.py`、`standard.py` 与 `config/skill_market_*reviewed.json`；仓库未过审 `skills/low-carbon-travel` 1.5.2 仍被拦在发现页与运行时之外（返回 `unreviewed_revision`），同名共存通过隔离合成已审样例验证。
2. **禁止未审文本/脚本进入运行时**：`ProgressiveSkillRouter` 仅加载审核且校验和匹配的 `SKILL.md` 与 `references/*.md`，严禁加载或执行 `scripts/`；`tool_dispatcher` 前置拦截越权工具与未授权脚本路径。
3. **市场真实生效状态与拒载治理**：HTTP 200 返回 `applied.status=admission_rejected` 或空注册时不标为已启用、不弹成功提示，管理页展示错误原因并禁试、提供重试/回退/移除；同名内置 `v2.0.0`（只读）与扩展 `v1.5.2`（可执行）拆分为独立卡片，操作扩展不影响内置。
4. **零生产污染与沙箱隔离**：所有 Python 测试经 `.dev-run/continuity-skills-20270101-local/check.py` 审计钩子离线隔离运行（禁外网/禁外部库写入），浏览器验证全程离线拦截合成 API，试用沙箱零 `/api/runs`、`/api/chat`、`/api/profile`、`/api/memory` 写入。

## 四、执行的完整验证命令与结果统计

1. **全量隔离 Python 回归（24 组套件，覆盖第一批 287+ 回归与本轮全部新增测试）**：
   - 命令：`python .dev-run/continuity-skills-20270101-local/check.py test_task_operation_20270101 test_travel_continuity_20270101 test_memory_correction_20270101 test_context_budget_20270101 test_progressive_skills_20270101 test_skill_market_state_20270101 test_skill_market test_skill_files_20261115 test_context_budget_opt1220 test_context_compactor test_context_pack_logic_20261023 test_context_optimization_20261223 test_profile_domains test_task_context_20261022 test_travel_plan_state_context_20261212 test_itinerary_journey_20261029 test_itinerary_followup_20261029 test_itinerary_plan_check_20261209 test_itinerary_unmatched_place_correction_20261208 test_context1221 test_context_progress1222 test_multiturn_context_contract test_recall_ranking_opt1221 test_session_state_opt1221`
   - 结果：**408 passed, 0 failed in 37.47s**。
2. **桌面与移动端浏览器端到端验收（Playwright 离线合成 API）**：
   - 命令：`$env:NODE_PATH="C:\Users\25034\AppData\Roaming\npm\node_modules"; node tests/market_safety_20270101.cjs`
   - 结果：**4/4 视口全过**（`1280×800`、`360×740`、`1440×900`、`390×844`），验证了发现/场景方案/我的技能三流程、同名内置/扩展独立卡、HTTP 200 `admission_rejected` 与空体不误报、异常包禁试与重试/回退/移除、只读指导与可执行逐项授权及受限态、试用沙箱零写入、键盘操作与 Esc 返回焦点、零横向溢出与移动端 `>=44px` 触控热区。
3. **既有基线对照（不可消除的预期失败项说明）**：
   - `test_skill_market_quality_20261206::test_public_market_only_admits_curated_executable_product_package`（1 failed, 2 passed）：因仓库内真实 `skills/low-carbon-travel` 1.5.2 当前尚未更新 `config/skill_market_local_reviewed.json` 校验和，按红线要求保留审核拦截（`unreviewed_revision`），不盲改白名单放行。
   - `tests/skills_market_ui.cjs`：4 项技能市场 UI 断言全过；末尾既有聊天 `.retry-btn` 断言超时（未修改聊天流代码，属既有独立问题）。

## 五、已知限制与下一步

- 本轮全部验证均为本地合成数据、模拟 SDK 与离线拦截浏览器验收，**未部署上线**，不构成真实公网服务或自然人行为减排证据。
- 若后续需要放行仓库 `skills/low-carbon-travel` v1.5.2，需按独立人工审核流程核验包内容后更新 `config/skill_market_local_reviewed.json`，再按受管发布流程上线。

---

## 六、第二阶段补充实施记录（长期演进与人工放行准备 · `task_50ea3ab888bb`）

- **设计文档**：[continuity-skills-phase2-20270101.md](../design/continuity-skills-phase2-20270101.md)
- **人工放行审核包**：[skill-release-review-20270101.md](skill-release-review-20270101.md)（含固定信息块、6 项人工勾选清单、9 份文件防 TOCTOU 哈希、CE-6.1~6.3 强制阻断项核验表与 `config/skill_market_local_reviewed.json` 干跑草案；**未改动** `quality.py` 与正式白名单）

### 1. 本阶段分工与文件增量
- **Track A（Antigravity `self` 子代理 · `Memory Governance & Experience Loop Engineer`）**：
  - 新增：`src/memory/deletion_proof.py`、`tests/test_memory_deletion_and_experience_20270101.py`
  - 修改（均已在 `before.json` 备份）：`src/memory/long_term.py`、`src/agent/experience.py`
- **Track B & Track C（主集成负责人 Antigravity 独占 `core.py`/公共契约与最终集成）**：
  - 新增：`src/agent/skill_orchestrator.py`、`tests/test_skills_migration_orchestrator_20270101.py`、`docs/design/continuity-skills-phase2-20270101.md`、`docs/operations/skill-release-review-20270101.md`、以及全量产品技能三层目录文件：
    - `skills/energy-planning/references/appliance-baseline.md`、`skills/energy-planning/references/report-contract.md`
    - `skills/policy-query/references/evidence-grading.md`
    - `skills/carbon-accounting/SKILL.md`、`skills/carbon-accounting/references/factor-boundaries.md`、`skills/carbon-accounting/references/report-export.md`
    - `skills/daily-behavior-coaching/SKILL.md`、`skills/daily-behavior-coaching/references/ttm-if-then.md`
    - `skills/memory-continuity/SKILL.md`、`skills/memory-continuity/references/retraction-and-isolation.md`
  - 修改（均已在 `before.json` 备份，累计全部修改文件 **29 份**）：`src/agent/skill_router.py`、`src/agent/core.py`、`web/skills.js`、`tests/market_safety_20270101.cjs`、`docs/PROJECT_MEMORY.md`。

### 2. 第二阶段独立评审反例（CE-4.1 ~ CE-6.3）核对结果
| 编号 | 反例要求 | 验证结果 | 对应测试 |
|---|---|---|---|
| **CE-4.1** | 6 类存储 `DeletionProof` 原子性（任一库失败仅返 `PARTIAL_FAILED`+`failed_stores`，严禁提前签发 `VERIFIED_COMPLETE`；`snapshot_ts <= deletion_epoch` 拒写零复活；终态 6 库 `post_verify_query_count==0`+摘要签名） | **通过** | `test_memory_deletion_and_experience_20270101.py` |
| **CE-4.2** | `ExperienceStore` 过滤偶发基建故障（5xx/超时/限流）；新经验默认 `candidate`；晋升 `active` 强校验无泄漏留出报告（`holdout` 与 `source` 不相交、pass_rate、安全零回归、PII/金丝雀零命中）；未脱敏经验严格绑定 `(tenant_id, user_id)` | **通过** | `test_memory_deletion_and_experience_20270101.py` |
| **CE-4.3** | 单调 `policy_epoch` + CAS、`revoked` 不可逆禁同版本复活、撤回后推理零执行 | **通过** | `test_memory_deletion_and_experience_20270101.py` |
| **CE-5.1** | 全量 6 产品技能 100% 通过三层静态校验；多技能热切换按当前活跃技能重算工具权限交集（切回只读后前序写工具立拦） | **通过** | `test_skills_migration_orchestrator_20270101.py::test_ce_5_1_*` |
| **CE-5.2** | 自主重规划硬上界（`MAX_REPLAN_STEPS=2`、`MAX_SKILL_HANDOFFS=2`）+ 状态指纹环路熔断（防 A->B->A 震荡）+ 同 `(session_id, skill_id, sha256, compaction_epoch)` 零重复 Tier 2/3 注入 + 确定性降级（保留上一可用方案与手动重试/改用其他技能出口） | **通过** | `test_skills_migration_orchestrator_20270101.py::test_ce_5_2_*`、`market_safety_20270101.cjs` |
| **CE-5.3** | 自主重规划不得隐式调用 `allow_implicit_invocation=False` 技能；并行分支写操作校验 `plan_epoch` 与有效 `step_lease`，过期分支零副作用 | **通过** | `test_skills_migration_orchestrator_20270101.py::test_ce_5_2_and_ce_5_3_*` |
| **CE-6.1** | 防同名遮蔽内置 v2.0.0（默认流量 100% 走内置 v2.0.0，零降级） | **通过** | `test_skills_migration_orchestrator_20270101.py::test_ce_6_1_to_6_3_*` |
| **CE-6.2** | 审批摘要不可变绑定 `bundle_sha256` + 逐文件哈希防 TOCTOU；运行期强制 `scripts_enabled=False` | **通过** | `test_skills_migration_orchestrator_20270101.py::test_ce_6_1_to_6_3_*`、`skill-release-review-20270101.md` |
| **CE-6.3** | 平台侧能力白名单封顶（忽略包内自声明超集 `allowed-tools`）+ 默认 `allow_implicit_invocation=False` + 审核包 6 项强制阻断核验表与一键吊销 | **通过** | `test_skills_migration_orchestrator_20270101.py::test_ce_6_1_to_6_3_*`、`skill-release-review-20270101.md` |

### 3. 全量回归验证统计（第一阶段 + 第二阶段合并）
1. **隔离 Python 全量回归（27 组套件）**：
   - 命令：`python .dev-run/continuity-skills-20270101-local/check.py test_task_operation_20270101 test_travel_continuity_20270101 test_memory_correction_20270101 test_memory_deletion_and_experience_20270101 test_agent_experience_20261130 test_context_budget_20270101 test_progressive_skills_20270101 test_skills_migration_orchestrator_20270101 test_skill_market_state_20270101 test_skill_market test_skill_files_20261115 test_context_budget_opt1220 test_context_compactor test_context_pack_logic_20261023 test_context_optimization_20261223 test_profile_domains test_task_context_20261022 test_travel_plan_state_context_20261212 test_itinerary_journey_20261029 test_itinerary_followup_20261029 test_itinerary_plan_check_20261209 test_itinerary_unmatched_place_correction_20261208 test_context1221 test_context_progress1222 test_multiturn_context_contract test_recall_ranking_opt1221 test_session_state_opt1221`
   - 结果：**437 passed, 0 failed in 58.99s**。
2. **Playwright 4 视口浏览器验收**：
   - 命令：`$env:NODE_PATH="C:\Users\25034\AppData\Roaming\npm\node_modules"; node tests/market_safety_20270101.cjs`
   - 结果：**4/4 视口全过**（`1280×800`、`360×740`、`1440×900`、`390×844`），覆盖三流程卡片、市场审核状态（`审核中`禁更新/`已通过人工审核`/驳回原因+确认回退）、同名内置/扩展独立卡、多技能切换（已授权不重复授权）、重规划降级横幅（保留上一可用方案 + 手动重试/改用其他技能出口）、Esc/Tab/Enter 键盘可操作性与零横向溢出。

---

## 七、群主批准 `low-carbon-travel` v1.5.2 本地审核清单写入与复验（2027-01-01 · `task_b8dd75c5d4b5`）

- **批准与写入**：群主于 2027-01-01 批准 Item 4，按既有 schema 将 `config/skill_market_local_reviewed.json` 中 `"low-carbon-travel"` 更新为 `4cdf9658a5ab1bdb76b0641795022a3400af882cd69e5d8fe73d31c1794d02c7`（原件已备份于 `.dev-run/continuity-skills-20270101-local/before/config/skill_market_local_reviewed.json`，未修改 `src/skill_market/quality.py`；同步更新 `test_skill_market_state_20270101.py` 与 `test_progressive_skills_20270101.py` 适配已放行断言并保留未审包拦截测试）。
- **复验结果**：
  1. `python .dev-run/continuity-skills-20270101-local/check.py test_skill_market_quality_20261206 test_skill_market_state_20270101 test_progressive_skills_20270101 test_skills_migration_orchestrator_20270101 test_skill_market` -> **40 passed, 0 failed in 4.29s**（`test_skill_market_quality_20261206` 全绿，CE-6.1~6.3 默认流量仍 100% 走内置 v2.0.0、运行期禁脚本、未审包仍拦截）。
  2. `node tests/market_safety_20270101.cjs` -> **4/4 视口全过**（`1280×800`、`360×740`、`1440×900`、`390×844`）。
- **一键回滚**：`Copy-Item -Force "D:/green-agent/.dev-run/continuity-skills-20270101-local/before/config/skill_market_local_reviewed.json" "D:/green-agent/config/skill_market_local_reviewed.json"`。

---

## 八、受管发布上线与线上只读验活记录（2027-01-01 · `task_e002a8720e9c`）

- **发布脚本**：`scripts/publish_continuity_skills_20270101.py`（基于现网受管版本 `20261231-022242-79ce66` 限定合并 42 份目标文件，零无关脏文件、零 `.dev-run/` 与测试文件混入；合入现网 `tool_dispatcher.py` 的 `duplicate_names` 安全热修复防止回退）。
- **版本与指纹**：
  - 上线前基线 Release：`20261231-022242-79ce66`（`manifest_sha256=5d3ab620e398712ed7f8c1c446b9c0a1a00f3bbdbb8f09852fd27334cb246a95`，690 文件）
  - **当前线上 Release**：`20270101-125936-1732e1`（`manifest_sha256=cc741e59d476e2345ad12425cbfcb4eadd22e15586cf757a349c831b80f5a6de`，703 文件：42 份限定目标文件 + 661 份原样未改文件）
  - 独立守护运行：`run_id=217075891f2a44cd98fdea004b4a6dd7`（经 `Win32_Process` 独立进程拉起，脱离任务作业对象，端口 `127.0.0.1:8001` + 命名隧道 `https://greenagent.top` + `data-prod`）
- **生产数据热备**：`D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270101-125936-1732e1/`（26 个 SQLite 库全部通过 `PRAGMA quick_check = ok`）。
- **线上只读验活结果（`REAL_SERVICE_TECH`，零真实用户写入）**：
  - `python scripts/publish_continuity_skills_20270101.py verify`：**22/22 探针全过**（`http_ok: true`、`all_ok: true`、`local_ready: true`、`status: running`、`restarts: {server: 0, tunnel: 0}`）；
  - 本地 `http://127.0.0.1:8001` 与公网 `https://greenagent.top` 均通过 `/`, `/api/ready`, `/skills.js`, `/codex-ui.css`, `/eco-companion-v1.png`, `/stream-client.js`, `/company-panel.js` 精确字节哈希比对，以及 `/api/skills`, `/api/conversations`, `/api/notes`, `/api/runs/lookup` 匿名 `401` 鉴权检查；
  - 已部署版本只读目录校验确认 `low-carbon-travel` v1.5.2（`gate=approved`, `scope=local`）与内置 `low_carbon_travel` v2.0.0 独立共存、`system_guides=["skill-creator"]`；新服务启动日志零报错（56 篇 KB 文档 + MCP 5 工具正常就绪）。
- **一键回滚命令**：
  ```powershell
  python scripts/publish_continuity_skills_20270101.py rollback
  ```
  （将 `.public-run/release.json` 回切至 `20261231-022242-79ce66`；工作树未执行 `git commit/push`，其余无关未提交文件完整保留）。

---

## 九、P0 安装修复、skill-creator 全量体检、Pack JSON 流程编排与技能市场 UI v2 重塑（2027-01-01 · `task_3a20842da4da`）

- **状态**：**已受管发布上线 `20270101-141635-3c679a`（本地与公网 `https://greenagent.top` 26/26 只读探针全过，独立常驻进程运行）**。
- **设计依据**：[skill-market-pack-workflow-20270101.md](../design/skill-market-pack-workflow-20270101.md) · **体检报告**：[skill-health-audit-20270101.md](skill-health-audit-20270101.md) · **发布脚本**：`scripts/publish_skill_market_v2_20270101.py`
- **发布版本、备份与回滚**：
  - 上线前基线：`20270101-125936-1732e1`（`manifest_sha256=cc741e59d476e2345ad12425cbfcb4eadd22e15586cf757a349c831b80f5a6de`，703 文件）
  - **当前线上 Release**：`20270101-141635-3c679a`（`manifest_sha256=fdbb65d2a30494fb11d4fff6ebf316e012b92a82a8eb72602d8ebfb9317120f0`，720 文件：28 份限定目标文件 + 692 份原样未改文件；另于 `src/server/routers/system.py` 注册 `/skill-market-v2.css` 静态白名单路由）
  - 独立守护运行：`run_id=6ffa3efb0a2c4e098b911974a17667a7`（经 `Win32_Process` 独立拉起，端口 `127.0.0.1:8001` + `https://greenagent.top`，`restarts={server:0, tunnel:0}`，启动日志零报错）
  - 生产库热备：`D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270101-141635-3c679a/`（26 个 SQLite 库全部 `PRAGMA quick_check = ok`）
  - 线上只读验活：`python scripts/publish_skill_market_v2_20270101.py verify` -> **26/26 探针全过**（`http_ok: true`, `all_ok: true`, `local_ready: true`, `status: running`；`/`、`/skills.js`、`/skill-market-v2.css`、`/codex-ui.css` 等双端字节哈希精确一致；`/api/skills` 与 `/api/packs/detail` 匿名 `401` 门禁生效；发布目录确认 P0 安装路由放行、Pack 4-Tab 就绪）
  - **一键回滚命令**：`python scripts/publish_skill_market_v2_20270101.py rollback`（回切至 `20270101-125936-1732e1`）

---

## 十、聊天页现代 Composer 重构、端到端真流式输出与流式显化（2027-01-01 · `task_81941c3b9242`）

- **状态**：**已受管发布上线 `20270101-143804-4a037b`（本地与公网 `https://greenagent.top` 28/28 只读探针全过，独立常驻进程运行）**。
- **设计依据**：[chat-true-streaming-composer-20270101.md](../design/chat-true-streaming-composer-20270101.md) · **发布脚本**：`scripts/publish_chat_stream_v2_20270101.py`
- **发布版本、备份与回滚**：
  - 上线前基线：`20270101-141635-3c679a`（`manifest_sha256=fdbb65d2a30494fb11d4fff6ebf316e012b92a82a8eb72602d8ebfb9317120f0`，720 文件）
  - **当前线上 Release**：`20270101-143804-4a037b`（`manifest_sha256=730ecde36609d20a8c17ffdc2e8cdcbe7173c198748f1f3751cb3e980e8d6d7d`，722 文件：12 份限定目标文件 + 710 份原样未改文件）
  - 独立守护运行：`run_id=44179b5a9e6c4ee691212f473bc72e4b`（经 `Win32_Process` 独立拉起，`status=running`、`local_ready=true`、`restarts={server:0, tunnel:0}`，启动日志零报错）
  - 生产库热备：`D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270101-143804-4a037b/`（26 个 SQLite 库全部 `PRAGMA quick_check = ok`）
  - 线上只读验活：`python scripts/publish_chat_stream_v2_20270101.py verify` -> **28/28 探针全过**（`http_ok: true`, `all_ok: true`；`/`、`/chat-composer-v2.css`、`/chat-composer-v2.js`、`/stream-client.js?v=20270101.1`、`/codex-stream.js?v=20270101.1`、`/skill-market-v2.css` 等双端 SHA-256 精确匹配，鉴权门禁正常）
  - **一键回滚命令**：`python scripts/publish_chat_stream_v2_20270101.py rollback`（回切至 `20270101-141635-3c679a`）

---

## 十一、五项实测缺陷修复、Pack/Harness/Loop/RSI 轨迹升级、能力盘点与个人自建/.zip导入（2027-01-01 · `task_49f53dc02e10`）

- **状态**：**已受管发布上线 `20270101-162319-524acd`（本地与公网 `https://greenagent.top` 28/28 只读探针全过，独立常驻进程运行）**。
- **设计依据**：[opt-fix-and-trace-v2-20270101.md](../design/opt-fix-and-trace-v2-20270101.md) · **能力缺口盘点**：[capability-gap-audit-20270101.md](capability-gap-audit-20270101.md) · **发布脚本**：`scripts/publish_opt_fixes_20270101.py`
- **发布版本、备份与回滚**：
  - 上线前基线：`20270101-143804-4a037b`（`manifest_sha256=730ecde36609d20a8c17ffdc2e8cdcbe7173c198748f1f3751cb3e980e8d6d7d`，722 文件）
  - **当前线上 Release**：`20270101-162319-524acd`（`manifest_sha256=302f2ed6e8c5fa702067e09bb6204c83ea0c4303dd378548388efbae72416155`，724 文件：16 份限定目标文件 + 708 份原样未改文件）
  - 独立守护运行：`run_id=1fa83f6678d043c899af66592b694c3b`（经 `Win32_Process` 独立拉起，`status=running`、`local_ready=true`、`restarts={server:0, tunnel:0}`）
  - 生产库热备：`D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270101-162319-524acd/`（26 个 SQLite 库全部 `PRAGMA quick_check = ok`）
  - 线上只读验活：`python scripts/publish_opt_fixes_20270101.py verify` -> **28/28 探针全过**（`http_ok: true`, `all_ok: true`；`/`、`/i18n.js?v=19`、`/chat-composer-v2.css`、`/chat-composer-v2.js`、`/stream-client.js?v=20270101.1`、`/codex-stream.js?v=20270101.1`、`/skills.js`、`/skill-market-v2.css` 双端 SHA-256 精确匹配，鉴权门禁 `401` 正常）
  - **一键回滚命令**：`python scripts/publish_opt_fixes_20270101.py rollback`（回切至 `20270101-143804-4a037b`）
- **六大核心交付**：
  1. **HTML 出行报告零大块空白**：[travel_plan_report.html](file:///D:/green-agent/src/agent/templates/travel_plan_report.html) 改为独立左右双列容器（`.report-col-main` / `.report-col-side`），彻底消除 `#arrival` 与 `#compare` 跨行留白（实测间距 `<=24px`）。
  2. **真实中/英双语切换**：升级 [i18n.js](file:///D:/green-agent/web/i18n.js)、[chat-composer-v2.js](file:///D:/green-agent/web/chat-composer-v2.js)、[stream-client.js](file:///D:/green-agent/web/stream-client.js)、[stream_runs.py](file:///D:/green-agent/src/server/stream_runs.py) 与 [core.py](file:///D:/green-agent/src/agent/core.py)，切换 `#lang-switcher-select` 即时刷新导航、欢迎页、Composer、技能市场文案（不动用户输入、slug 与版本号），并将 `locale` 透传后端。
  3. **单一「低碳出行规划」Skill + 根治 `host_first_shadowed`**：[catalog.py](file:///D:/green-agent/src/skill_market/catalog.py) 与 [skills.js](file:///D:/green-agent/web/skills.js) 在用户主视图统一为单一权威卡片（内置 v2.0.0 与扩展 v1.5.2 切换保留在详情页分段控件）；[loader.py](file:///D:/green-agent/src/skill_market/loader.py) 放行已审第一方 `host_backed=True` 扩展启停，不再出现 `host_first_shadowed` 锁死。
  4. **Composer `N 项知识/画像` 真实交互浮层**：新增 `#composer-ctx-drawer`（「知识」「画像」双组开关 +「全部关闭」「完成」+ 键盘/Esc），实时 ±1 刷新计数并透传 `context_sources` 至后端。
  5. **Pack → Step → 市场 Skill → Harness / Loop / RSI 轨迹**：新增 [execution_trace_v2.py](file:///D:/green-agent/src/agent/execution_trace_v2.py)，遵循 5 条安全红线（单 Stage `max_loops<=3`、离线候选沉淀 `online_hot_mutation=False`、过滤瞬态 5xx/超时错），前端渲染层级卡片且 Skill 徽章可直达详情。
  6. **个人 Skill/技能包自建、在线编辑与 `.zip` 导入**：新增 [user_workspace.py](file:///D:/green-agent/src/skill_market/user_workspace.py) 与 10 个 `/api/skills/user/*`、`/api/packs/user/*` 用户隔离路由，支持 `+ 新建技能`、`.md` 在线编辑、安全 `.zip` 上传（防 Zip Slip、禁脚本、过三层与 `safety.py` 扫描）、`+ 新建/复制技能包` 与四 Tab 在线编辑（平台要求官方只读）。
- **验收证据**：
  - 隔离 Python 回归（31 组，含新增 [test_opt_fixes_20270101.py](file:///D:/green-agent/tests/test_opt_fixes_20270101.py)）：**460 passed, 0 failed**。
  - Playwright 4 视口 E2E（[opt_verify_20270101.cjs](file:///D:/green-agent/tests/opt_verify_20270101.cjs) + [chat_stream_ui_20270101.cjs](file:///D:/green-agent/tests/chat_stream_ui_20270101.cjs)）：**8/8 视口全过**，5 张验收截图保存在 `D:/green-agent/.dev-run/opt-verify-20270101/`。

- **无用摆设清理与改造对照清单**：
  1. `.welcome-pet`（已隐藏的重复宠物装饰节点）-> 清理移除，空态欢迎区升级为 3 列低碳场景卡片（低碳出行规划 / 家庭节能改造 / 低碳政策与碳排解读，每卡 3 条无敏感画像真实提问）。
  2. `.codex-composer-hint`（静态重复底部提示文字）-> 清理移除，空间让给双层 Composer 底部真实功能工具栏。
  3. `#command-menu`（旧单列 `/skill` 弹窗）-> 替换为 `#composer-slash-panel` 双栏快捷命令面板（顶部 `技能 | 编排包 | 指令 | 模式` 4 Tab + 左侧真实计数分类 + 右侧带来源徽章列表 + `Tab`/`↑↓`/`Enter`/`Esc` 键盘导航 + 底部「管理已安装技能」入口）。
  4. `#turn-plan`（左侧孤立「先计划」按钮）-> 收敛整合至左下角 `智能路由` 模式切换 pill（`智能路由` / `先规划再确认` / `指定编排包`）。
  5. `#voice-input-button`（无浏览器 `SpeechRecognition` 支持时的无效按钮）-> 仅在浏览器真实支持时展示，否则自动隐藏避免死按钮。
  6. 保留真实联通后端的 `#new-chat-btn`、`#history-toggle-btn`、`#notes-open-btn`、`#memory-open-btn`、`#artifact-toggle-btn`。
- **后端端到端真流式重构**：
  - [client.py](file:///D:/green-agent/src/llm/client.py)：新增 `chat_stream_with_tools()`，支持 OpenAI-SDK 兼容接口的 `stream=True` 真 token 流与工具调用增量解析，每 chunk 校验 `cancel_event` 并即时 `_close_stream`。
  - [tool_runtime.py](file:///D:/green-agent/src/agent/tool_runtime.py)：`BudgetedLLM` 透传 `chat_stream` 与 `chat_stream_with_tools`。
  - [tool_dispatcher.py](file:///D:/green-agent/src/agent/tool_dispatcher.py)：新增 `_stream_llm_step()`，将无工具直答、ReAct 迭代步与 `max_steps` 收尾全部升级为真 token 流，彻底删除事后 `splitlines()` 伪打字机循环。
  - [core.py](file:///D:/green-agent/src/agent/core.py)：修复 `chat_react` 仅在 `global_plan` 非空时才透传 `on_delta` 的伪流式根因，改为无条件透传 `on_delta` 与 `cancel_event`。
  - [stream_runs.py](file:///D:/green-agent/src/server/stream_runs.py) & [runs.py](file:///D:/green-agent/src/server/routers/runs.py)：新增结构化 `stage`、`tool_start`/`tool_done` 与基于 `context_budget.estimate_request_tokens` 的真实 `context_usage` 事件；SSE 响应增加 `Content-Encoding: identity` 防止代理压缩缓冲。
- **前端 Composer v2 与流式显化**：
  - 新增 [chat-composer-v2.css](file:///D:/green-agent/web/chat-composer-v2.css) 与 [chat-composer-v2.js](file:///D:/green-agent/web/chat-composer-v2.js)（已同步注册于 [system.py](file:///D:/green-agent/src/server/routers/system.py) 静态白名单），升级 [stream-client.js](file:///D:/green-agent/web/stream-client.js)、[codex-stream.js](file:///D:/green-agent/web/codex-stream.js) 与 [index.html](file:///D:/green-agent/web/index.html)。
  - 实时渲染 `delta`（`requestAnimationFrame` 即时落盘无人工节流）+ 柔和呼吸光标 + 实时阶段条（完成后收起为阶段耗时摘要，停止生成时移除光标并附「已停止生成」标注且保留已输出正文）+ `context_usage` 驱动右下角 SVG 上下文占用圆环与 tooltip。
- **全量隔离验收结果**：
  1. Python 隔离回归（30 组套件，含新增 [test_true_streaming_20270101.py](file:///D:/green-agent/tests/test_true_streaming_20270101.py)）：**455 passed, 0 failed in 56.43s**。
  2. Playwright 4 视口 E2E（[chat_stream_ui_20270101.cjs](file:///D:/green-agent/tests/chat_stream_ui_20270101.cjs) + [market_safety_20270101.cjs](file:///D:/green-agent/tests/market_safety_20270101.cjs)）：**8/8 视口全过**（`1280×800`、`360×740`、`1440×900`、`390×844`）。
  3. 验收截图保存于 `D:/green-agent/.dev-run/chat-stream-ui-20270101/`：`welcome-composer-1280.png`、`slash-palette-1280.png`、`context-ring-tooltip-1280.png`、`streaming-live-1280.png`、`chat-mobile-360.png`。

- **四大核心成果**：
  1. **P0 根因修复（`安装失败：资源不存在`）**：定位 `src/server/app.py` `_public_gateway_blocks()` 拦截了 `PUBLIC_GATEWAY=true` 下所有 `/api/skills` 写请求并返回 HTTP 404；现放行受鉴权技能生命周期端点，同时在 `src/server/routers/skills.py` 增加公网准入守卫（仅允许已通过 `gate=="approved"` 的精选本地包，拒绝远程/未审来源返回 403），`src/skill_market/catalog.py` 输出规范相对来源 `local:skills/<name>` 以兼容本地与受管 release 目录。
  2. **`skill-creator` 全量体检与整改**：全量扫描 10 个 `skills/*` 目录并修复 `profile-intake`、`profile-mining`、`typesafe-ai`（补齐 `When to use`、`metadata`、`allow-implicit-invocation` 与 Tier 3 `references/usage-boundaries.md`，保持 `validate_package` 100% 通过）；`src/skill_market/files.py` 为内置核心技能关联展示 `SKILL.md` + `references/` + `impl/<file>.py`，告别裸露单文件 `builtin.py`；未改动已锁定的 `skills/low-carbon-travel`（SHA-256 保持不变）。
  3. **技能包 JSON 流程编排引擎（CE-7.1 ~ CE-7.4 全覆盖）**：新增 `src/skill_market/pack_workflow.py`（`PackWorkflowEngine`、`load_pack_four_tabs`、`read_pack_doc_file`）及 `/api/packs/detail`、`/api/packs/file`，为 `packs/low-carbon-travel-pack` 与 `packs/household-energy-pack` 落地 `workflow.json`、`global_requirements/{platform,business}.md` 与 `stage_specs/<stage>/*.md` 四层资产；强制验证人工卡点不可绕过与令牌绑定（CE-7.1）、阶段规范仅目录注入与离场不驻留（CE-7.2）、多候选停机确认与步间回执契约（CE-7.3）、权限四层交集只收不扩与递归校验（CE-7.4）。
  4. **前端技能市场 v2、IDE 可折叠目录树详情页与技能包四 Tab UI**：新增 `web/skill-market-v2.css`，升级 `web/index.html` 与 `web/skills.js`：
     - 顶部 `技能市场 | 已安装技能 | 我的技能 | 技能包（编排包）` + 搜索 + 卡片/列表切换，全面消除原生灰按钮；
     - 技能详情页：4 格状态卡 + 顶部版本/来源切换器（`内置 v2.0.0` / `扩展 v1.5.2` 同步刷新）+ `概览 | 文件 | 安全与权限` Tab；`文件` Tab 左侧 IDE 可折叠目录树（`SKILL.md` 置顶、文件夹 `aria-expanded` 折叠、彩色图标、缩进递进）+ 右侧 Frontmatter 卡片/Markdown 渲染/等宽 `pre > code` + 渲染/原文切换 + `复制文件内容`（反馈“已复制”）；
     - 技能包详情页四 Tab：`执行流程`（桌面左右分栏高亮行号 JSON + 步骤卡点点击联动；360px 手机端 JSON 默认折叠）、`全局要求`（`全量注入上下文` 徽章 + 可展开平台/业务要求）、`阶段规范`（`仅目录注入上下文` 徽章 + 可搜索阶段树 + 按需预览）、`技能`（桌面 3 列等高网格，手机零溢出）。
- **验证与截图证据**：
  1. 全量隔离 Python 回归（29 组套件）：**451 passed, 0 failed in 52.12s**（含 `test_pack_workflow_and_install_20270101`、`test_skill_standard_20261115`、`test_skill_market_quality_20261206`、`test_skill_files_20261115` 及既有全部 24 组回归）。
  2. 4 视口 Playwright E2E（`tests/market_safety_20270101.cjs`）：**4/4 视口全过**（`1280×800`、`360×740`、`1440×900`、`390×844`），全部反回退 CSS/DOM/键盘/沙箱断言通过。
  3. 关键截图已保存于 `D:/green-agent/.dev-run/skill-ui-verify-20270101/`：`market-list-1280.png`、`skill-detail-tree-1280.png`、`pack-workflow-1280.png`、`pack-global-1280.png`、`pack-stage-specs-1280.png`、`pack-skills-1280.png`、`market-mobile-360.png`、`pack-mobile-360.png`。




---

## 十、技能包全 4-Tab 可编辑化（CoW 用户隔离）、13 个真实 3 层原子 Skill 落地与沙箱成熟度只读核查（`task_a0f4a8e1ac15` · 本地验收）

- **日期**：2027-01-02
- **状态**：**本地已实现并全部通过隔离自动化验证与 4 视口 Playwright 验收**（按要求未做生产部署、未执行 `git commit/push`）。
- **设计依据**：[pack-editable-atomic-skills-20270101.md](../design/pack-editable-atomic-skills-20270101.md)
- **沙箱只读核查报告**：[sandbox-audit-20270102.md](sandbox-audit-20270102.md)

### 1. 改动清单
1. **新增 13 个真实 3 层原子 Skill 目录（`skills/<slug>/SKILL.md` + `references/*.md`）**：
   - 低碳出行全能包（7 个）：`travel-intent-intake`、`travel-route-acquisition`、`travel-itinerary-orchestrator`、`travel-carbon-audit`、`travel-preference-ranker`、`travel-behavior-closure`、`travel-delivery-presenter`；
   - 家庭节能全能包（6 个）：`energy-profile-belief-sync`、`energy-tariff-subsidy-lookup`、`energy-feasibility-filter`、`energy-utility-v2-ranker`、`energy-behavior-closure`、`energy-interactive-reporter`；
   - 全部 13 份 100% 通过 `standard.validate_package`、`validate_skill_package_three_tier` 与 `safety.scan_package`（`unauthorized == []`）。
2. **市场注册、按用户卸载/重加与全部技能包 4-Tab 用户隔离 CoW 覆盖层**：
   - `src/skill_market/catalog.py`：新增 `PACK_ATOMIC_SKILL_SLUGS` 与 `atomic_pack_entries()`（不改动 `quality.py` 与既有 `local_entries()`）；
   - `src/skill_market/files.py`：显式映射 13 个原子 Skill 目录以支持 IDE 目录树浏览（同时保持 `test_skill_files_20261115.py` 零回归）；
   - `src/skill_market/pack_workflow.py`：升级 `load_pack_four_tabs()` 合并真实 `SKILL.md` 中文名与描述（彻底消除「该技能包挂载的原子能力」占位文案），新增 `PackWorkflowEngine.for_user(user_id, pack_id)` 运行时优先加载用户 CoW 覆盖层；
   - `src/skill_market/user_workspace.py`：新增 `get_user_skill_state`/`set_user_skill_installed`（按用户隔离卸载/重新加入）、`resolve_pack_dir_for_user`/`ensure_user_pack_cow`/`delete_user_pack_stage_file`/`reset_user_pack`（官方内置包首次编辑自动 CoW 克隆到用户隔离目录，支持一键恢复官方默认，同步更新 `workflow.json` `mounted_skills`）；
   - `src/server/routers/skills.py` & `src/server/app.py`：合并用户级原子技能状态与 CoW 技能包覆盖层，新增 `POST /api/packs/user/stage-delete`、`POST /api/packs/user/reset`、`POST /api/skills/user/visibility`，并放行公网鉴权用户隔离 `/api/skills/user/*` 路由。
3. **前端全 4-Tab 直接编辑与一键恢复默认**：
   - `web/skills.js` & `web/skill-market-v2.css`：修复 `/api/packs/detail` 水合契约与 `loadSkillMarket({ keepDetail: true })` 防保存后关闭弹窗；为所有技能包（含官方内置包）开放 Tab 1 JSON 实时语法校验编辑与 `+ 添加步骤`、Tab 2 业务要求编辑保存、Tab 3 新建目录/新建规范/编辑/删除、Tab 4 真实描述展示 + 查看详情 + 移除 + `+ 添加技能` 选择器，以及顶部「个人已定制」徽章与「恢复官方默认」按钮；原子 Skill 卡片支持单用户「卸载 / 重新加入」。
4. **新增自动化测试与沙箱只读核查**：
   - `tests/test_pack_editable_atomic_skills_20270101.py`（5 项全覆盖）；
   - `tests/pack_editable_verify_20270101.cjs`（4 视口 Playwright E2E + 关键验收截图留档于 `.dev-run/pack-editable-verify-20270101/`）；
   - `docs/operations/sandbox-audit-20270102.md`（代码侧 6 链路实测 + 本机 Docker 29.5.2 / WSL2 只读探测 + P0/P1/P2 三阶段沙箱蓝图）。

### 2. 验证结果
- **31 组隔离 Python 回归套件**：`460 passed, 0 failed in 66.87s`；
- **4 视口 Playwright 端到端验收**：`1280×800`、`360×740`、`1440×900`、`390×844` **4/4 全过**，9/9 交互与反回退断言全过，零横向溢出；截图保存于 `D:/green-agent/.dev-run/pack-editable-verify-20270101/`；
- **沙箱成熟度实测**：`run_isolated_python_calc` 的 AST 门禁与 Win32 Job Object (`job_enforced=True`) 及 `sandbox_env()` 环境变量净化生效，但 `run_sandboxed` 缺少 OS 级 FS 隔离（可读取 `.env`）与 OS 级 Egress/SSRF 拦截（raw socket 可直连 `127.0.0.1:8001`）；宿主机已装 Docker 29.5.2 与 WSL2（当前未启动），已输出 P0/P1/P2 三阶段建设方案。
