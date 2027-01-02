---
name: energy-feasibility-filter
description: 基于住房产权、设备现状、预算上限与用户排除项执行家庭节能行动客观可行性过滤 G，并对舒适优先项实施软降权而非粗暴删除，保留透明可行池。
license: MIT
allowed-tools: "profile_read, energy_planning"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "客观可行性过滤 G 与软降权保留池"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 已完成家庭画像与本地电价政策核查，需要从候选家庭节能措施库中筛出真正可执行的可行集 `G`，并透明保留软降权备选项。

## 何时不使用（负向排除）

- 禁止在未读取 `excluded_actions` 与产权/租房约束时直接给出全量通用建议清单。

## 输入与输出契约

- **输入**：`candidate_actions[]`、`EnergyBeliefLedger`（含 `housing_type`、`excluded_actions`、`already_doing`、`comfort_priority`）。
- **输出**：`FeasibleActionPool`，包含 `hard_feasible[]`、`soft_penalized[]`（带降权原因）与 `filtered_out[]`（带排除依据）。

## Harness 门禁要求

- **E2 舒适优先软降权守卫（锁定门禁）**：对涉及热舒适/便利度调整的措施（如空调升温 1℃），当用户偏好舒适优先时实施软降权并保留在透明可行池，严禁隐式丢弃或强推违背安全红线的措施。

## Loop 自愈规则

- 若严格过滤后可行项少于 2 条，自动补充零改造、零舒适损失的轻量待机/峰谷错峰措施，并透明提示用户。

## RSI 反思与沉淀点

- 统计各类排除项触发频率，离线改进候选行动的前置条件标签精度。

## 参考手册

- 详见 [客观可行性过滤 G 与软降权透明池规范](references/feasibility-soft-penalty.md)。
