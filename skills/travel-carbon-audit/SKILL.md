---
name: travel-carbon-audit
description: 基于权威中国交通排放因子核算各候选出行方式的同口径碳排放量与相对基准减排量，执行机动方式零碳排防造假、缺失值诚实保留与碳普惠估算审计。
license: MIT
allowed-tools: "carbon_calc, carbon_inclusive_estimator"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "交通碳排与核算边界审计"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 已取得真实路线距离与交通方式构成，需要对步行、骑行、地铁、公交、新能源车、燃油车及高铁/航班进行同口径碳排核算与减排对比。

## 何时不使用（负向排除）

- 缺少真实距离数据时禁止编造碳排数值；水费/非交通账单不可直接折算交通碳排。

## 输入与输出契约

- **输入**：`RouteEvidenceBundle`（含各方式 `distance_m` 与子路段换乘信息）、`carbon_factors_version`。
- **输出**：`CarbonAuditReport`，包含每方案 `co2_g`、`saving_vs_car_g`、`emission_factor_source`、`boundary_notes` 及 `audit_passed`。

## Harness 门禁要求

- **G3 碳排完整性守卫（锁定门禁）**：燃油车、网约车、公交、地铁、高铁等机动方式在 `distance_m > 0` 时严禁输出 `0 g CO2`；无法核算的路段必须保留 `unknown/UNEXEC`，不得补零混算。
- 明确标注排放因子来源文件（如 `config/carbon_factors.json` 及权威文献年份）。

## Loop 自愈规则

- 若检测到多段联运缺失子段方式标签，自动回退一步补查子段类型（最多 1 轮）；仍缺失则以保守边界说明输出，不捏造合计。

## RSI 反思与沉淀点

- 统计各类联运换乘场景下的因子覆盖缺口，离线沉淀至知识库更新清单。

## 参考手册

- 详见 [交通碳排核算边界与防造假门禁](references/carbon-boundary-audit.md)。
