---
name: personal-carbon-account
description: 管理跨领域（出行/家庭能源/政策与行为）个人碳账户与不可变证据账本：强幂等入账、实测与自报物理隔离、家庭总表与居家EV充电防双算、不可变因子版本锁定与关联回算。
license: MIT
allowed-tools: "carbon_calc, carbon_inclusive_estimator, energy_bill_compare"
metadata:
  version: "1.0.0"
  category: "carbon"
  name-cn: "个人碳账户与不可变证据账本"
  pack-id: "personal-carbon-account-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户查看个人碳账户余额、导入多来源电费账单与充电凭证、执行同因子版本历史回放或新因子显式对比回算，以及申请撤销错误入账记录。

## 何时不使用（负向排除）

- 禁止将口头打卡、自报减排混入 `verified_co2e_kg`；禁止跨账号合并日期或数值相近的记录。

## 输入与输出契约

- **输入**：`user_id`（服务端注入）、`idempotency_key`、`evidence_type`、`channel`、`activity_period`、`energy_or_distance`、`factor_version`。
- **输出**：`AccountSummary`（`verified_co2e_kg` 与 `self_reported_co2e_kg` 物理分列）、`reconciliation_status`、`factor_receipt` 与 `audit_trail`。

## Harness 门禁要求

- **强幂等防冲突**：同 `idempotency_key` 同载荷返回原记录；同键异参拒绝并返回冲突，余额零变化。
- **总表与 EV 防双算**：总表 300 kWh 已含居家 EV 充电 60 kWh 时，无论导入顺序，合并核算仅计 300 kWh（拆分家庭其余 240 kWh + EV 60 kWh）。

## 参考手册

- 详见 [个人碳账户幂等与防双算规范](references/carbon-account-ledger-spec.md)。
