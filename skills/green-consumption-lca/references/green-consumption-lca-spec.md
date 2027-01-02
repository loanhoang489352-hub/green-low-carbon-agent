# 绿色消费全生命周期与反漂绿规范（green-consumption-lca）

## 1. 二手隐含碳与品类均值规则

- 二手产品默认按制造隐含碳 `[0.20, 0.30]` 比例计提，严禁记为 `0`。
- 缺品牌官方实测 PCF 时，强制标注 `source_tier="category_average"`、`is_estimated=true` 与「按品类均值估算，非品牌官方核算」。

## 2. 14 寸笔记本手算基准

- 维修：`[30.00, 45.50]` kgCO2e/年；二手：`[36.50, 66.67]` kgCO2e/年；新品：`[69.50, 104.75]` kgCO2e/年；推荐 `keep_or_repair`，相对新品年均减碳 `[24.00, 74.75]`（`dominance="strict"`）。
