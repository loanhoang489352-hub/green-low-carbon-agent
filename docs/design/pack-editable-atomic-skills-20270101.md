# 技能包全 4-Tab 可编辑化（CoW 用户隔离）与真实 3 层原子 Skill 建设设计方案

- **日期**：2027-01-01
- **任务 ID**：`task_a0f4a8e1ac15`
- **范围**：本地实现、隔离自动化测试与 4 视口 Playwright 验收截图（本阶段不做生产部署与 git push）
- **约束**：保留 `src/skill_market/quality.py`、`skills/low-carbon-travel/` 固定 SHA-256 及工作区其他并行未提交文件不变。

## 1. 目标与问题依据

1. **消除占位原子技能说明**：当前 `packs/low-carbon-travel-pack/pack.json`（7 个原子 Skill）与 `packs/household-energy-pack/pack.json`（6 个原子 Skill）挂载的 13 个原子能力尚未具备独立的 3 层 `skills/<slug>/` 规范包，且 `/api/packs/detail` 返回结构与前端 `openPackDetail` 期望字段错位，导致 Tab 4 退回占位文案「该技能包挂载的原子能力。」。
2. **全部技能包（含官方内置包）直接支持 4-Tab 在线编辑**：此前仅个人新建技能包具备编辑接口，官方内置包（`low-carbon-travel-pack`、`household-energy-pack`、`green-policy-audit-pack`）无法直接在 4-Tab 详情页编辑。需要引入**用户隔离 Copy-on-Write (CoW) 覆盖层**与一键「恢复官方默认」机制。

## 2. 方案设计

### 2.1 13 个真实 3 层原子 Skill 规范包（`skills/<slug>/`）

严格遵循 `skill-creator` 与 `src/skill_market/standard.py` 规范（顶层仅含 `name`、`description`、`license`、`compatibility`、`metadata`、`allowed-tools`，`description` 单行且 `<= 260` 字符，`metadata` 内全为字符串值，无可执行脚本，`safety.py` 扫描 `unauthorized == []`）：

- **低碳出行全能包（7 个）**：
  1. `travel-intent-intake`（出行意图与四元信念提取）
  2. `travel-route-acquisition`（高德/天气多方式路线取证）
  3. `travel-itinerary-orchestrator`（多日行程局部依赖重算编排）
  4. `travel-carbon-audit`（交通碳排与核算边界审计）
  5. `travel-preference-ranker`（四维偏好效用排序与曝光记录）
  6. `travel-behavior-closure`（TTM 阶段与 If-Then 行动闭环）
  7. `travel-delivery-presenter`（交互式 HTML 报告与地图交付）
- **家庭节能全能包（6 个）**：
  8. `energy-profile-belief-sync`（家庭画像与四元信念投影）
  9. `energy-tariff-subsidy-lookup`（省级因子/阶梯峰谷电价/国补核查）
  10. `energy-feasibility-filter`（客观可行性过滤 G 与软降权保留池）
  11. `energy-utility-v2-ranker`（四维多属性效用排序 utility_v2）
  12. `energy-behavior-closure`（五阶段脚手架/If-Then/六类障碍闭环）
  13. `energy-interactive-reporter`（沙箱交互式家庭节能 HTML 报告引擎）

每个目录包含 `SKILL.md`（含 `When to use`、负向排除、输入/输出契约、Harness 门禁、Loop 自愈、RSI 反思点）及至少 1 份 `references/*.md` 规则细则手册。

### 2.2 技能市场注册与按用户卸载/重新加入

- `src/skill_market/catalog.py` 新增 `atomic_pack_entries()`（通过 `PACK_ATOMIC_SKILLS` 显式清单加载这 13 个真实 3 层包，不修改 `quality.py` 与现有 `local_entries()` 行为）。
- `src/skill_market/files.py` 支持为这些原子技能返回 `SKILL.md` 与 `references/*.md` 目录树预览。
- `src/skill_market/user_workspace.py` 新增用户级状态文件 `skill_state.json`，提供 `get_user_skill_state(user_id)` 与 `set_user_skill_installed(user_id, slug, installed: bool)`，支持单用户卸载/停用或重新加入某原子 Skill，绝不修改仓库源码且用户间隔离。
- `GET /api/skills` 合并用户级状态，新增 `POST /api/skills/user/visibility` 供前端切换「卸载 / 重新加入」。

### 2.3 全部技能包 4-Tab 用户隔离 CoW 覆盖层与运行时生效

- **CoW 机制（`src/skill_market/user_workspace.py`）**：
  - `resolve_pack_dir_for_user(user_id, pack_id)`：优先返回 `SKILL_MARKET_DIR/user_workspaces/u_<hash>/packs/<pack_id>`，不存在则回退到 `packs/<pack_id>`。
  - `ensure_user_pack_cow(user_id, pack_id)`：当用户编辑官方内置包时，首次写入自动将 `packs/<pack_id>/` 完整克隆到用户隔离目录（含 `pack.json`、`workflow.json`、`global_requirements/`、`stage_specs/`），官方源码只读不动。
  - `update_user_pack_workflow`、`update_user_pack_business`、`save_user_pack_stage_file`、`delete_user_pack_stage_file`、`update_user_pack_skills` 均自动调用 `ensure_user_pack_cow`，支持对任意官方内置包或个人包直接保存。
  - `reset_user_pack(user_id, pack_id)`（`POST /api/packs/user/reset`）：删除用户 CoW 覆盖层并恢复官方默认。
- **元数据与 4-Tab 同步**：
  - `load_pack_four_tabs(pack_dir, user_skills_root=...)` 解析挂载技能时，同时兼容下划线/连字符 slug（如 `travel_intent_intake` -> `skills/travel-intent-intake`），读取真实 `name_cn` 与 `description`，并回退检查 `pack.json` 与用户自建技能目录，彻底消灭占位文案。
  - `GET /api/packs/detail` 与 `GET /api/packs/file` 使用 `resolve_pack_dir_for_user(user_id, pack_id)`，返回包含 `four_tabs` 与 `has_user_override` 标记的完整对象。
  - `PackWorkflowEngine.for_user(user_id, pack_id)` 运行时优先加载用户 CoW 目录，确保用户编辑后的 `workflow.json`、`business.md`、`stage_specs/` 与 `mounted_skills` 实时生效。

### 2.4 前端 4-Tab 直接编辑体验（`web/skills.js` & `web/skill-market-v2.css`）

- 技能包详情弹窗顶部展示「个人已定制」徽章（当 `has_user_override` 为真）与一键「恢复官方默认」按钮。
- **Tab 1（执行流程）**：提供「编辑流程」按钮，切换为可编辑 JSON 文本域 + 实时 `JSON.parse` 语法状态校验 + 「+ 添加步骤」快捷按钮 + 「保存流程」按钮，保存后即时刷新 JSON 与步骤卡流。
- **Tab 2（全局要求）**：「平台要求（官方维护）」保持只读；「业务要求」提供「编辑」「保存」「取消」按钮，实时持久化到用户 CoW 覆盖层。
- **Tab 3（阶段规范）**：左侧目录树顶部提供「+ 新建目录」「+ 新建规范文件」按钮；右侧文件预览区提供「编辑」「保存」「删除」按钮，支持对任意阶段 `.md` 文件在线修改保存。
- **Tab 4（技能）**：顶部提供「+ 添加技能」选择器弹窗（列出市场已注册技能、13 个原子技能与用户自建技能）；每张挂载技能卡展示真实描述 + 「查看详情」 + 「移除」按钮，变更同步更新 `pack.json` 与 `workflow.json` 的 `mounted_skills`。

## 3. 验证与回退计划

- **Python 隔离回归**：运行全量既有 31 个测试套件 + 新增 `tests/test_pack_editable_atomic_skills_20270101.py`，覆盖 13 个原子 Skill 3 层规范与安全扫描、市场注册与用户卸载/重加、官方包 4-Tab CoW 编辑、跨用户隔离、运行时读取编辑结果与一键恢复默认（目标 0 失败）。
- **4 视口 Playwright 验收**：运行 `tests/pack_editable_verify_20270101.cjs`（`1280×800`、`360×740`、`1440×900`、`390×844`），验证真实原子技能目录树详情与 `low-carbon-travel-pack` 全 4-Tab 编辑闭环，截图留档于 `.dev-run/pack-editable-verify-20270101/`。
- **回退**：全部改动均限于本地工作区，用户 CoW 数据位于独立隔离目录，一键 `POST /api/packs/user/reset` 即可清除用户覆盖层。
