---
name: policy-boundary-evidence-gate
description: 执行双碳政策与碳核算最终口径边界审计、A/B 级权威来源校验、跨年政策时效阻断及跨口径混算拒答门禁，确保未核验项绝不伪装为确定结论或确定收益。
license: MIT
allowed-tools: "policy_query, tariff_calculator, subsidy_matcher"
metadata:
  version: "1.0.0"
  category: "policy"
  name-cn: "口径边界核验与反混淆拒答门禁"
  pack-id: "green-policy-audit-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 作为政策与碳核算编排包的最后一道锁定门禁，在向用户交付政策解读、补贴测算或排放因子结论前强制核验口径一致性、时效性与来源完整性。

## 何时不使用（负向排除）

- 不可被简单请求短路策略跳过；即使前置检索已返回文本，未经本门禁核验也不得直接签发确定补贴金额或跨能源碳排合计。

## 输入与输出契约

- **输入**：`RrfEvidenceList`、`OntologyInferenceTrace`、`draft_claim`、`as_of_date`。
- **输出**：`PolicyBoundaryVerdict`，包含 `gate_passed`、`provenance_tier`（A/B/UNVERIFIED）、`validity_status`（`active`/`pending_verification`/`expired`/`regional_conditions_required`）、`abstention_reason` 与 `sanitized_answer`。

## 失败示例（边界约束）

- **反例 1（跨口径混算）**：将自来水节约费用按电网排放因子折算成 CO2 减排量 -> **必须拦截拒答**（`P2_boundary_abstention`）。
- **反例 2（过期政策当确定收益）**：2027 年询问家电补贴却直接套用已过期 2026 政策并承诺「必得 2000 元」 -> **必须拦截**，标为「待核验/已过期」并禁用「必得」「必领」措辞。

## Harness 门禁要求

- **P1 权威分级溯源** + **P2 反混淆拒答（锁定门禁）**：`CO2` 与 `CO2e` 分列，历史排放因子版本锁定不静默漂移。

## 参考手册

- 详见 [口径边界核验与反混淆拒答红线](references/boundary-abstention-gate.md)。
