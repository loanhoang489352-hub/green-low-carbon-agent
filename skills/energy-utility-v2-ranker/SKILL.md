---
name: energy-utility-v2-ranker
description: 使用四维连续决策效用模型 utility_v2（省钱、减碳、舒适、省事）对可行家庭节能措施排序，输出分项效用堆叠分解、估算区间说明与主推行动组合。
license: MIT
allowed-tools: "energy_planning, tariff_calculator"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "四维多属性效用排序 utility_v2"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 已通过客观可行性过滤 `G`，需要根据用户的省钱/减碳/舒适/省事偏好权重对家庭节能措施进行量化排序与组合推荐。

## 何时不使用（负向排除）

- 未通过可行性过滤或缺少电价/排放因子依据时禁止直接输出精确金额排序。

## 输入与输出契约

- **输入**：`FeasibleActionPool`、`TariffSubsidyEvidence`、`preference_weights W`（四维权重）。
- **输出**：`UtilityV2Ranking`，包含每项行动的 `saving_cny_range`、`saving_co2_kg_range`、四维得分拆解、`estimated` 标记与排序理由。

## Harness 门禁要求

- **E3 边界诚实守卫（锁定门禁）**：所有基于假设使用时长或功率推导的节电金额必须标注 `estimated=true` 与区间上下限，未实测时严禁将多类估算硬加为单一「保证节省」数字。

## Loop 自愈规则

- 当某项措施在舒适权重提高后排名剧烈变动时，同步输出敏感性提示（例如「若更看重省电费，可将空调峰谷策略调至首位」）。

## RSI 反思与沉淀点

- 对比用户通过报告滑块实时调整的权重与初始默认权重，仅在脱敏后离线用于默认权重校准研究。

## 参考手册

- 详见 [utility_v2 四维多属性效用模型规范](references/utility-v2-model.md)。
