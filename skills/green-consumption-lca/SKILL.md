---
name: green-consumption-lca
description: 并行评估消费品继续使用/维修、二手与高能效新品的全生命周期年化碳排区间，二手严禁将制造隐含碳记为0，缺品牌实测PCF强制标品类均值估算并拦截反漂绿绝对宣称。
license: MIT
allowed-tools: "green_consumption_lca, policy_query"
metadata:
  version: "1.0.0"
  category: "consumption"
  name-cn: "绿色消费全生命周期与反漂绿评估"
  pack-id: "green-consumption-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户权衡数码产品或家电「继续使用/维修 vs 二手 vs 换新」的全生命周期碳排与年化摊销对比，需要规避漂绿宣传与用电重复计入。

## 何时不使用（负向排除）

- 严禁使用「绝对零碳」「零排放」「100%环保」「完全无碳」等绝对化漂绿措辞；严禁将二手产品的制造隐含碳记为 0。

## 输入与输出契约

- **输入**：商品品类、维修/二手/新品隐含碳与使用期耗电区间、使用年限、`brand_pcf_verified`、`household_electricity_already_counted`。
- **输出**：三方案年化 `[low_kg, high_kg]` 区间、相对新品减碳区间与支配性（`strict`/`overlap`）、`source_tier`、`is_estimated` 及反漂绿审计结果。

## 参考手册

- 详见 [绿色消费全生命周期与反漂绿规范](references/green-consumption-lca-spec.md)。
