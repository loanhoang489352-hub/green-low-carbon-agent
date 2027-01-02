---
name: energy-tariff-subsidy-lookup
description: 核查 31 省 2023 权威电网排放因子、省级居民阶梯与峰谷分时电价政策，以及 2025-2026 家电以旧换新国补条款与补贴比例，附带权威来源溯源。
license: MIT
allowed-tools: "tariff_calculator, subsidy_matcher, policy_query"
metadata:
  version: "2.0.0"
  category: "energy"
  name-cn: "省级因子/阶梯峰谷电价/国补核查"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 需要结合用户所在省市精确测算峰谷价差收益、阶梯电价跨档节省、电网碳排因子及一级/二级能效家电以旧换新国补金额。

## 何时不使用（负向排除）

- 尚未明确省市时禁止套用外省电价冒充本地政策，须先确认省市或明确说明采用全国均值假设。

## 输入与输出契约

- **输入**：`province`、`city`、`monthly_kwh`（可选）、`tou_enabled`、`target_appliances[]`。
- **输出**：`TariffSubsidyEvidence`，包含 `grid_factor_kg_per_kwh`、`tiered_rates`、`tou_peak_valley_rates`、`subsidy_rules[]` 及每条数据的 A/B 级权威来源标识。

## Harness 门禁要求

- **E1 权威溯源守卫**：每项电价档位、电网因子与国补比例必须附带可核查文件/标准来源，严禁编造地方补贴上限或虚假截止日期。

## Loop 自愈规则

- 若区县级细则未收录，自动回退至省级居民阶梯/峰谷电价标准并明确标注「省级基准，区县细则请以供电局账单为准」。

## RSI 反思与沉淀点

- 汇总用户高频查询但知识库暂缺的省市分时电价时段，离线列入知识库增补清单。

## 参考手册

- 详见 [省级电网因子与阶梯峰谷电价核查手册](references/tariff-subsidy-provenance.md)。
