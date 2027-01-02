---
name: low-carbon-diet-swap
description: 基于 7 大类中国家庭食材 LCA 区间提供每周 1–2 餐温和低碳替换建议，执行过敏原硬排除、蛋白均衡下限、严格减碳过滤与不可覆盖非医学声明，全程无责备焦虑文案。
license: MIT
allowed-tools: "low_carbon_diet"
metadata:
  version: "1.0.0"
  category: "diet"
  name-cn: "低碳饮食温和替换与营养边界"
  pack-id: "low-carbon-diet-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户希望在不牺牲日常饮食享受与基础蛋白摄入的前提下，每周温和替换 1–2 餐高碳食材并查看餐盘碳排拆解。

## 何时不使用（负向排除）

- 严禁强制全周全素；严禁输出「治疗」「临床处方」「替代药物」等医学宣称；严禁忽略过敏原/忌口或宣称等重替换即营养等价。

## 输入与输出契约

- **输入**：原餐食材与克重、`swaps_per_week`（`1 <= K <= 2`）、`allergens[]`、`exclusions[]`。
- **输出**：单餐与周净减碳区间、蛋白下限核验（`P_swap >= max(20g, 0.85 * P_orig)`）、不可覆盖的 `medical_disclaimer` 常量。

## 参考手册

- 详见 [中国家庭 7 大类食材 LCA 与温和替换规范](references/low-carbon-diet-spec.md)。
