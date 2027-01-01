# 第二阶段设计方案：长期记忆治理、全量技能三层迁移、统一编排与人工放行审核包

- **日期**：2027-01-01
- **范围**：仅限本地实现与隔离合成验收；严禁修改生产环境、真实用户数据、外部付费调用，严禁 git commit/push/发布，严禁修改 `src/skill_market/quality.py` 或直接改写 `config/skill_market_local_reviewed.json` 放行未审包。

## 一、Track A：长期记忆治理（DeletionProof）与程序性经验闭环（ExperienceStore）

1. **跨存储统一遗忘与删除证明（`src/memory/deletion_proof.py` + `src/memory/long_term.py`）**：
   - `UnifiedDeletionCoordinator` 协调 6 个存储域：短期会话（`short_term`）、结构化语义记忆（`structured`）、认知情景/回合记忆（`cognitive`）、用户画像与图谱（`profile_graph`）、衍生 Wiki（`wiki`）、旧版长期记忆表（`legacy_long_term`）。
   - `LongTermMemory` 增设 `legacy_tombstones` 表与 `purge_matching()`，并在 `search_memories` / `get_user_memories` / `add_memory` 拦截已墓碑化条目，阻断旧表历史条目复活或串入新召回。
   - 遗忘后执行 6 域零残留复查，生成带单调 `tombstone_version`、各存储清理计数、`zero_residue_verified` 与 SHA-256 `proof_digest` 的 `DeletionProof`；严格保护独立表单事实与其他账号隔离。
2. **程序性记忆闭环（`src/agent/experience.py`）**：
   - 扩展 `LESSONS` 支持 `energy` 域（`energy_verify_baseline`），并保留全部既有 `travel`/`general` 规则与契约。
   - 补齐闭环 API：`record_failure_attribution`（失败归因 -> 草稿态 `candidate`，默认不生效）-> `validate_holdout`（独立留出集与回归集校验 -> `verified`）-> `activate`（版本化启用）-> `rollback`（一键撤回/回退上一版本）-> 受预算约束的 `recall(..., max_chars=...)` 与 `record_decision_usage`（记录规则是否实际参与决策）。

## 二、Track B：全量产品技能三层迁移与统一动态技能编排（有界自主重规划）

1. **全量产品技能迁移至 Agent Skills 三层规范**：
   - 在已试点 `skills/low-carbon-travel` 基础上，补齐 `skills/energy-planning`、`skills/policy-query` 的 Tier 3 分支 `references/*.md`，并新增 `skills/carbon-accounting`、`skills/daily-behavior-coaching`、`skills/memory-continuity` 三层目录（Tier 1 元数据 -> Tier 2 `SKILL.md` 正文 -> Tier 3 `references/*.md` 按需分支）。
   - 在 `src/agent/skill_router.py` 将全部 6 个产品域 `SkillSpec` 统一接入审核门禁、校验和/版本强绑定、单飞去重、`allow_implicit_invocation`、`allowed-tools` 与脚本隔离守卫（未审包继续被拦并安全回退内置宿主指引）。
2. **跨领域统一动态技能编排器（`src/agent/skill_orchestrator.py` + `src/agent/core.py`）**：
   - 统一串联出行、家庭节能、通用问答的「技能选择 -> 渐进加载 -> 统一上下文/预算守卫 -> 工具/领域执行与结果校验 -> 有界自主重规划（`max_replans <= 2`，防死循环去重，零候选/可重试工具异常时受控改写重试或降级澄清，越权立即中止）」，并记录可观测编排轨迹与程序性经验参与状态。

## 三、Track C：人工放行审核包（`docs/operations/skill-release-review-20270101.md`）

- 对仓库真实 `skills/low-carbon-travel` v1.5.2 及全部迁移/既有产品技能执行只读安全扫描（Manifest/Frontmatter 校验、SHA-256 摘要、`safety.py` 静态风险扫描、`scripts/` 权限与外部依赖审计、内置 `v2.0.0` 边界对照）。
- 输出结构化人工放行审核包与 `config/skill_market_local_reviewed.json` 精确 dry-run 草案（不改动正式白名单），附签字后生效与回滚步骤。

## 四、备份与验收

- 修改任何尚未进入 `.dev-run/continuity-skills-20270101-local/before.json` 的文件前先备份并更新 `before.json`；新增文件单列于实施记录。
- 验证：在隔离沙箱复跑既有 408 项 Python 回归 + Track A/B 新增全部反例与集成测试 + 4 视口 Playwright E2E 验证。
