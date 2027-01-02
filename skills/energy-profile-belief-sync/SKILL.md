---
name: energy-profile-belief-sync
description: 读取并投影家庭常住人口、住房面积、主要家电清单、月度电水气基线、舒适度偏好与排除行动，构建家庭节能四元作用域信念账本并标注待确认缺项。
license: MIT
allowed-tools: "profile_read, profile_intake"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "家庭画像与四元信念投影"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户咨询家庭省电、电费优化、家电改造或生成家庭节能报告，需要先盘点家庭基线资料与长期排除项。

## 何时不使用（负向排除）

- 仅查询单条通用家电耗电常识（如「一级与三级空调能效差多少」）时，可直接问答而不强制触发完整画像盘点。
- 出行通勤场景不使用，应改用 `travel-intent-intake`。

## 输入与输出契约

- **输入**：`user_query`、`user_profile`（人口、省市、面积、家电、电费/燃气费/水费、已做行动 `already_doing`、排除行动 `excluded_actions`）。
- **输出**：`EnergyBeliefLedger`，显式区分已确认事实 `F`、长期画像 `B0`、本次临时约束 `C(σ)`、四维权重 `W` 与缺失槽位 `missing_fields`。

## Harness 门禁要求

- **E3 边界诚实守卫**：缺失月度电费或家电型号时必须标注 `estimated=true` 或 `UNEXEC`，严禁静默填 0 伪造基线。
- 跨轮强制保留 `excluded_actions` 与 `already_doing`，不得反复推荐用户已明确拒绝或已在做的措施。

## Loop 自愈规则

- 关键省市或峰谷电价资格不明时，执行一次一问澄清（最多 2 轮），避免连续轰炸多个表单问题。

## RSI 反思与沉淀点

- 记录高频家庭设备口语表述（如「老定频空调」「电地暖」），离线丰富设备映射词表。

## 参考手册

- 详见 [家庭画像与四元信念投影契约](references/energy-belief-projection.md)。
