---
name: energy-saving-verification
description: 面向家庭两期与多期电费账单的节能效果复盘核验：执行 OCR 置信度门禁、账期天数归一化、价量分解、IPMVP 气象校正基线与不可变电力因子版本绑定，缺证据时降级不伪造节省。
license: MIT
allowed-tools: "energy_bill_compare, energy_planning, policy_query"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "家庭节能账单复盘与基线核验"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户上传两期或多期电费账单、抄表读数或家电能效标签，需要核验节能措施是否带来真实用电变化、拆分电价与用量影响，或检查是否满足 IPMVP 气象校正基线条件。

## 何时不使用（负向排除）

- 仅有单期账单或口头打卡记录时，不得声称实测节电；缺账期天数或置信度低于阈值时退回人工校对。

## 输入与输出契约

- **输入**：`previous_bill`、`current_bill`（`BillPeriod`）、可选历史月度账单与 HDD/CDD 气象数据、可选 `pinned_factor_version`。
- **输出**：`comparison_status`、`total_delta_kwh`、`daily_delta_kwh`、`daily_change_rate`、`unexplained_amount_cny`、`verified_savings_kwh`（不满足条件时为 `None`）及绑定 `factor_version` 的碳排回执。

## Harness 门禁要求

- **低置信/缺失拒补**：置信度 `< 0.90` 或缺失峰谷/日期字段一律置 `None` 并标记人工校对；禁止将开票日当作使用期。
- **区间跨零诚实**：IPMVP 预测区间跨零或拟合不达标（`R^2 < 0.75` 或 `CV-RMSE > 15%`）时降级输出，不报确定节省。

## 参考手册

- 详见 [两期账单比较与 IPMVP 核验细则](references/bill-ipmvp-verification.md)。
