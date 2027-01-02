---
name: energy-behavior-closure
description: 结合 TTM 五阶段首槽位功能支架、Beta-Bernoulli 能力阶梯、If-Then 执行意图与六类家庭节能障碍即时自救，推动节能建议落地为长期习惯。
license: MIT
allowed-tools: "ics_action_reminder, profile_read"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "五阶段脚手架/If-Then/六类障碍闭环"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 家庭节能措施已完成效用排序，需要为不同准备阶段的用户生成差异化行动启动支架、具体 `If-Then` 家庭触发规则与六类常见障碍自救方案。

## 何时不使用（负向排除）

- 仅查询静态政策或单项电费公式时跳过完整行为闭环。
- 严禁未经用户同意自动写入家庭画像或推送高频打扰通知。

## 输入与输出契约

- **输入**：`UtilityV2Ranking`、`ttm_stage`、`family_constraints`（老人/儿童/租房/作息）。
- **输出**：`EnergyBehaviorClosure`，包含 `ttm_scaffold`、`if_then_triggers[]`、`six_barrier_rescues[]` 与可选 `.ics` 提醒脚本。

## Harness 门禁要求

- **E4 行为脚手架完整性守卫**：五个 TTM 阶段必须输出互异的功能支架，且每条 `If-Then` 规则必须绑定真实家庭日常触发点（如「晚 22:00 谷电开启后启动洗衣机预约」）。

## Loop 自愈规则

- 用户反馈某项节能行动在家庭执行遇阻（如「家人忘记关待机电源」）时，立即从六类障碍自救库切换至自动化低阻力方案（如定时插座/智能排插）。

## RSI 反思与沉淀点

- 离线统计不同家庭结构下最易落地的 If-Then 触发句式，持续优化模板库。

## 参考手册

- 详见 [家庭节能 TTM 五阶段与六类障碍自救手册](references/energy-behavior-scaffolds.md)。
