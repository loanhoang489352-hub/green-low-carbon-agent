---
name: low-carbon-diet-consumption
description: "按食用量或商品型号估算生命周期碳足迹，比较原清单与替代清单。"
allowed-tools: "diet_consumption_lca"
metadata:
  runtime-name: "low_carbon_diet_consumption"
  category: "lifestyle"
  version: "1.0.0"
  when_to_use: "饮食碳足迹 / 食材碳排 / 商品碳足迹 / 低碳饮食 / 食品替代 / 消费碳排"
  allow-implicit-invocation: "true"
---

# 饮食与消费碳足迹

## When to use

用户要估算一餐、购物清单或替代情景的碳排时使用。餐饮金额、商品价格、食物生重及“吃了一份”均不能直接当成食用重量。

## 核算与说明

1. 询问实际食用量或商品型号、数量。保留用户的过敏原、饮食习惯和功能需求。
2. 调用 `diet_consumption_lca`。需要替换时，按相同用途和统计周期提交完整备选清单。查阅[支持的单位、因子和示例](references/usage.md)。
3. 列出排放较多的项目、因子来源和系统边界。食材采用组均值时应明确说明。若工具没有给出差额，先拆分口径。
4. 仅将正差额描述为估算可减少的 kg CO₂e。避免把同重量替换解读为营养等价。
