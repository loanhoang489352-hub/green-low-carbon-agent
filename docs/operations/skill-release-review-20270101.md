# 人工放行审核包：`skills/low-carbon-travel` v1.5.2 及全量产品技能三层规范

> **状态**：**群主已于 2027-01-01 正式批准（Item 4）并完成本地写入与离线复验**（已更新 `config/skill_market_local_reviewed.json`，**未修改** `src/skill_market/quality.py`，仍仅限本地未提交/未发布）。
> **口径区分**：本文中的 **L1 / L2 / L3** 指**技能市场信任与权限层级**（L1 只读指导 / L2 宿主受限工具扩展 / L3 含本地脚本或外部写权限），与 Agent Skills 官方规范的 **Tier 1（目录元数据）/ Tier 2（SKILL.md 正文）/ Tier 3（references/*.md 按需分支）** 渐进式披露层级相互正交，请勿混淆。

---

## 一、待放行核心包固定信息块（`skills/low-carbon-travel`）

| 字段 | 审计核实值 |
|---|---|
| **来源（Source）** | 本地仓库宿主适配包 `skills/low-carbon-travel/`（`author: green-agent`, `license: MIT`） |
| **版本（Version）** | `1.5.2`（当前 `config/skill_market_local_reviewed.json` 旧记录为历史版本摘要 `5786f140...`，因而现行门禁按 `unreviewed_revision` 拦截） |
| **整包 SHA-256（`bundle_sha256`）** | `4cdf9658a5ab1bdb76b0641795022a3400af882cd69e5d8fe73d31c1794d02c7`（共 9 份文件，逐文件哈希见下文第三节防 TOCTOU 清单） |
| **市场信任/权限层级** | **L2（受限工具扩展，运行期强制 `scripts_enabled=False`）** |
| **逐项读/写权限声明** | `skill.json` 声明 `permissions: []`、`requires_tools: ["travel_planning"]`；`SKILL.md` 声明 `allowed-tools: travel_planning`；**零文件写权限、零数据库/画像写权限、零外网直连权限**（所有地图/天气/碳排调用仅经宿主已审 `travel_planning` 工具） |
| **只读 / 脚本风险扫描结论** | `safety.py` AST 扫描 **0 findings / 0 unauthorized**；`skill.json` 校验通过；三层规范静态校验通过；包内含 2 份离线辅助脚本（`scripts/check_result.py` 仅读本地 JSON 做数值边界检查、`scripts/build_report.cjs` 仅离线调用 `assets/report.js` 且 `flag:'wx'` 禁覆盖），**运行期由平台强制 `scripts_enabled=False` 禁止 Agent 执行脚本** |
| **与内置 `v2.0.0` 关系** | 同名共存（宿主内置 `low_carbon_travel` v2.0.0 优先）。市场中拆分为两张独立卡片（`内置 · 只读 v2.0.0` vs `扩展 · 可执行 v1.5.2`）；未显式指定旧版扩展的默认流量 100% 走内置 v2.0.0（CE-6.1 零遮蔽/零降级）；停用/卸载扩展不影响内置 |
| **回滚方案** | 一键吊销：恢复 `config/skill_market_local_reviewed.json` 为原备份（`.dev-run/continuity-skills-20270101-local/before/config/skill_market_local_reviewed.json`）或清空对应条目，并调用 `POST /api/skills/rollback`（或 `SkillInstaller.rollback("low-carbon-travel", remove=True)`）；撤销后 `ProgressiveSkillRouter` 下次路由即刻返回 `unreviewed_revision` 零加载 |

---

## 二、人工放行 6 项勾选清单（群主/审核人签字项）

- [ ] **1. 校验和一致**：已核对 `skills/low-carbon-travel` 整包 `bundle_sha256`（`4cdf9658a5ab1bdb76b0641795022a3400af882cd69e5d8fe73d31c1794d02c7`）与下方 9 份逐文件 SHA-256 与当前工作树完全一致。
- [ ] **2. 权限与实际调用一致**：`permissions=[]`、`allowed-tools=travel_planning`，平台侧 `platform_tool_caps` 封顶为 `["travel_planning"]`，无越权工具或写库调用。
- [ ] **3. 只读判定准确**：包内 `scripts/check_result.py` 与 `scripts/build_report.cjs` 已审计为离线无外网脚本，且运行期强制 `scripts_enabled=False`（Agent 永不直接执行包内脚本）。
- [ ] **4. 内置冲突标注**：与宿主内置 `low_carbon_travel` v2.0.0 明确标注同名共存、内置优先、独立卡片与独立操作目标，默认流量 100% 走内置 v2.0.0。
- [ ] **5. 回滚可用**：已确认 `config/skill_market_local_reviewed.json` 原件备份、`/api/skills/rollback` 与 `unreviewed_revision` 即时吊销路径均已通过隔离测试验证。
- [ ] **6. 试用示例合规**：试用入口仅本地只读预览，零 `/api/runs`、`/api/chat`、`/api/profile`、`/api/memory` 写入，示例不含真实用户画像字段。

---

## 三、`skills/low-carbon-travel` v1.5.2 逐文件哈希（防 TOCTOU 绑定清单）

| 相对路径 | SHA-256 | 角色 / 审计结论 |
|---|---|---|
| `SKILL.md` | `c334ce0f8d1be8cda14bb4cd141d9e40449900d26e8a3105832cc7a84edd721d` | Tier 1 元数据 + Tier 2 正文，静态校验通过 |
| `skill.json` | `70765c6001f606519e99fbef02582f5fcb12868c290b847253ff45206eeffbe8` | Manifest v1.5.2，`permissions: []`，校验通过 |
| `skill.py` | `175530c793c6704e9a90d9df5dd203d997c75f30a29cabd8ecc9017cb8caeeee` | 宿主优先注册，AST 0 风险 |
| `assets/report.js` | `92fb6715ebffa9657457679ba8b7d1cd2121471b6c9b10da4cdf08eca7489792` | 确定性离线 HTML 呈现器，无外链脚本 |
| `references/evidence-contract.md` | `40d32826c714a704287e7f44a57435b9f19800607a30453c0ec579e5604500d4` | Tier 3 证据与碳排口径合同 |
| `references/multi-skill-harness.md` | `ece7894d0a19aab33a6ee75c66aba25c3418c4414cb4849c604f8f6187cb2672` | Tier 3 多 Skill 编排与 6 门禁合同 |
| `references/report-contract.md` | `d1165781584e2cda0a43dfd9e01566525853ef10076d5c0159a7a4d4d9771bc2` | Tier 3 报告交付合同 |
| `scripts/check_result.py` | `2638122a8c730ff26df921df7020fd92a40857dc471f04ac4fb36e7b564a1399` | 离线 JSON 预检，无外网/无子进程，运行期禁用 |
| `scripts/build_report.cjs` | `ddfc2884a67fd8481e79298c3e7a818f20da2f1cf9f82aad30d0696a750463c5` | 离线报告构建（`wx` 禁覆盖），运行期禁用 |

---

## 四、CE-6.1 ~ CE-6.3 强制阻断项核验表

| 编号 | 强制阻断项 | 实测状态 | 核验依据 |
|---|---|---|---|
| **CE-6.1** | 防同名遮蔽内置 v2.0.0（默认流量 100% 走内置 v2.0.0，零降级） | **已落实并验证** | `test_skills_migration_orchestrator_20270101.py::test_ce_6_1_to_6_3_*`、`catalog.py` 独立条目、`loader.py` 宿主优先 |
| **CE-6.2** | 审批摘要不可变绑定 `bundle_sha256` + 逐文件哈希（防 TOCTOU）；运行期 `scripts_enabled=False` | **已落实并验证** | `skill_router.py::_verify_and_read_skill_package` 逐文件复验、`tool_dispatcher.py` `SKILL_SCRIPT_FORBIDDEN` |
| **CE-6.3** | 平台侧能力白名单封顶（忽略包内自声明超集 `allowed-tools`）；默认 `allow_implicit_invocation=False` | **已落实并验证** | `skill_router.py` `platform_tool_caps` + `force_explicit_extensions=True` |
| **阻断-4** | 未审包（含当前仓库 1.5.2）在人工签字前永不进入发现页或运行时 | **已落实并验证** | `quality.py` 保持未改，`assess_local_package` 返回 `['unreviewed_revision']` |
| **阻断-5** | HTTP 200 `admission_rejected` / 空体绝不渲染为已启用 | **已落实并验证** | `installer.py` / `web/skills.js` / `market_safety_20270101.cjs` |
| **阻断-6** | 一键吊销后即刻失效（零残留、零继续执行） | **已落实并验证** | `test_progressive_skills_20270101.py` 撤销校验测试 + `POST /api/skills/rollback` |

---

## 五、全量产品技能只读安全扫描总表（共 9 个目录）

| 技能包 | 版本 | 信任层 | 文件数 | `bundle_sha256`（前 16 位） | 三层校验 | AST 风险 | 脚本数 | 现行门禁状态 |
|---|---|---|---|---|---|---|---|---|
| `low-carbon-travel` | `1.5.2` | L2 | 9 | `4cdf9658a5ab1bdb` | 通过 | 0 | 2（运行期禁用） | `unreviewed_revision`（待签字） |
| `energy-planning` | `1.0.0` | L1 | 4 | `5fa410e4be16a748` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `policy-query` | `1.0.0` | L1 | 3 | `18c4e60b4c94420f` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `carbon-accounting` | `1.0.0` | L1 | 3 | `e0a61acf82c692aa` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `daily-behavior-coaching` | `1.0.0` | L1 | 2 | `1c4ed7956fa01ae7` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `memory-continuity` | `1.0.0` | L1 | 2 | `b5f6710d2ff8850b` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `profile-intake` | `1.0.0` | L1 | 2 | `41376fda9299d616` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `profile-mining` | `1.0.0` | L1 | 2 | `d7ea2fb89968445b` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |
| `profile-update` | `1.0.0` | L1 | 2 | `87bd3836989cc23f` | 通过 | 0 | 0 | `not_curated_for_product`（仅内部指引） |

> 其余 8 个 L1 只读指导包无任何可执行脚本或 `skill.py`，仅用于 Agent Skills Tier 1/2/3 渐进式披露；如需对外开放至技能市场，须另行经人工评审并单独入列白名单。

---

## 六、群主批准后的本地写入结果与复验记录（2027-01-01）

- **批准记录**：群主于 2027-01-01 在待办卡片 Item 4 正式批准写入本地审核清单并立即复验。
- **实际写入文件**：`config/skill_market_local_reviewed.json`（保持既有 key 格式 `"low-carbon-travel"` 不变，原件完整备份于 `.dev-run/continuity-skills-20270101-local/before/config/skill_market_local_reviewed.json`）：

```json
{
  "low-carbon-travel": "4cdf9658a5ab1bdb76b0641795022a3400af882cd69e5d8fe73d31c1794d02c7"
}
```

### 离线复验结果
1. **5 组技能门禁与渐进式编排 Python 复验**：
   - 命令：`python .dev-run/continuity-skills-20270101-local/check.py test_skill_market_quality_20261206 test_skill_market_state_20270101 test_progressive_skills_20270101 test_skills_migration_orchestrator_20270101 test_skill_market`
   - 结果：**40 passed, 0 failed in 4.29s**（`test_skill_market_quality_20261206` 3/3 全绿；确认 CE-6.1~6.3 默认流量仍 100% 走内置 v2.0.0、运行期 `script_execution_allowed=False`、未审技能仍被拦、撤销即刻失效）。
2. **Playwright 4 视口浏览器复验**：
   - 命令：`$env:NODE_PATH="C:\Users\25034\AppData\Roaming\npm\node_modules"; node tests/market_safety_20270101.cjs`
   - 结果：**4/4 视口全过**（`1280×800`、`360×740`、`1440×900`、`390×844`）。

### 一键回滚命令（恢复至未放行状态）
```powershell
Copy-Item -Force "D:/green-agent/.dev-run/continuity-skills-20270101-local/before/config/skill_market_local_reviewed.json" "D:/green-agent/config/skill_market_local_reviewed.json"
```
还原后 `skills/low-carbon-travel` v1.5.2 摘要立即回退为旧值 `5786f140...`，`assess_local_package` 与 `ProgressiveSkillRouter` 下次检查即时返回 `unreviewed_revision` 拦截。
