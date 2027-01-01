# 全量 Skill 与技能包 `skill-creator` 体检与整改报告（2027-01-01）

## 一、体检范围与标准

依据仓库内置 `skills/.system/skill-creator/SKILL.md` 及 Agent Skills 三层渐进式披露规范，对全仓库 **10 个本地 Skill 目录（`skills/*`）**、**内置核心技能文件映射（`src/skill_market/files.py`）** 及 **技能包（`packs/*`）** 执行自动化静态体检，核查维度：
1. Frontmatter 完整性（`name`、有界单行 `description <= 260` 字符、`allowed-tools`、`allow_implicit_invocation`、`metadata.version`）；
2. 触发精准度（显式 `When to use` / 适用范围与负向边界排除）与正文行数控制（均 `<= 160` 行）；
3. Tier 1（元数据）→ Tier 2（`SKILL.md` 正文）→ Tier 3（`references/*.md` 等按需分支）目录合规性；
4. 权限声明与 `safety.py` AST 扫描一致性（`0 unauthorized findings`）；
5. 内置技能详情页文件展示结构（默认优先展示规范 `SKILL.md` 与 `references/`，底层 `builtin.py` 归入 `impl/` 可折叠查看）。

## 二、体检发现与整改结果对照

| 技能/模块 | 整改前发现 | 整改措施 | 整改后状态 |
|---|---|---|---|
| `skills/low-carbon-travel` (v1.5.2) | 符合三层规范（124 行、3 份 Tier 3 合同、0 AST 风险） | 保持不变（已由群主批准本地审核摘要） | **PASS** |
| `skills/energy-planning` (v1.0.0) | 符合三层规范（48 行、3 份 Tier 3 合同、0 AST 风险） | 保持不变 | **PASS** |
| `skills/policy-query` (v1.0.0) | 符合三层规范（46 行、2 份 Tier 3 合同、0 AST 风险） | 保持不变 | **PASS** |
| `skills/carbon-accounting` (v1.0.0) | 符合三层规范（22 行、2 份 Tier 3 合同、0 AST 风险） | 保持不变 | **PASS** |
| `skills/daily-behavior-coaching` (v1.0.0) | 符合三层规范（22 行、1 份 Tier 3 合同、0 AST 风险） | 保持不变 | **PASS** |
| `skills/memory-continuity` (v1.0.0) | 符合三层规范（22 行、1 份 Tier 3 合同、0 AST 风险） | 保持不变 | **PASS** |
| `skills/profile-update` (v1.0.0) | 符合三层规范（46 行、1 份 Tier 3 合同、0 AST 风险） | 保持不变 | **PASS** |
| `skills/profile-intake` (v1.0.0) | 缺 `allowed-tools`、`metadata.version` 与 `When to use` 触发边界 | 补齐 Frontmatter 字段与 `When to use`（含跳过项不推断边界） | **PASS** |
| `skills/profile-mining` (v1.0.0) | 缺 `allowed-tools`、`metadata.version` 与 `When to use` 负向排除 | 补齐 Frontmatter 字段与 `When to use`（排除假设/示例/试用/第三人称） | **PASS** |
| `skills/typesafe-ai` (v1.0.0) | 多行超长 `description` 导致 Tier 1 泄漏、缺 `allowed-tools`/`When to use`/`references/` | 收紧单行 `description`、标注 `allow_implicit_invocation: false`、补齐 `When to use` 与 `references/usage-boundaries.md` | **PASS** |
| `src/skill_market/files.py`（内置技能映射） | 内置技能详情页仅裸露单个 `builtin.py` | 关联映射至对应 `skills/<slug>/` 三层目录（`SKILL.md` 置顶），底层实现归档至 `impl/<file>.py` | **PASS** |
| `packs/*`（领域技能包） | 既有 `pack.json` 仅有拓扑摘要，缺结构化 `workflow.json`、四层上下文目录（`global_requirements/`、`stage_specs/`）与人工卡点 | 落地 `workflow.json`、`global_requirements/`、`stage_specs/` 与 `PackWorkflowEngine`（含 CE-7.1~7.4 守卫） | **PASS** |

## 三、复检结论

10/10 技能目录全部通过 `validate_skill_package_three_tier` 静态校验、`When to use` 触发边界核验与 `safety.py` AST 扫描（`0 unauthorized findings`）；内置核心技能详情页与技能包四层上下文契约均已对齐并通过隔离回归测试。
