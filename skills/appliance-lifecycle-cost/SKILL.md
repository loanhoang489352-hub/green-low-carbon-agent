---
name: appliance-lifecycle-cost
description: 基于 NIST 全生命周期成本（LCC）与隐含碳回本期评估家电维修与换新决策，并结合光伏自发自用余电与峰谷电价求解 EV/大功率家电分时排程（强校验功率上限与出发截止）。
license: MIT
allowed-tools: "energy_planning, tariff_calculator"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "家电全生命周期LCC与光储谷电调度"
  pack-id: "smart-home-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户权衡老旧家电「继续使用/维修 vs 换新」的经济与隐含碳账，或安排 EV 充电、洗衣机、热水器在光伏余电与谷电时段错峰运行。

## 何时不使用（负向排除）

- 若换新隐含碳回本期超过设备寿命或净增生命周期碳排，严禁推荐「换新更环保」；排程超出功率上限或出发截止时间必须标记不可行。

## 输入与输出契约

- **输入**：`repair_vs_replace` 现金流与隐含碳参数；或光伏发电/基础负荷/峰谷电价/设备功率与截止时刻。
- **输出**：`repair_lcc`、`replace_lcc`、`carbon_payback_years`、`recommend_replace_as_greener`；或满足功率/截止约束的分时排程与增量成本。

## 参考手册

- 详见 [家电 LCC 隐含碳回本期与光伏余电排程规范](references/lcc-pv-scheduling.md)。
