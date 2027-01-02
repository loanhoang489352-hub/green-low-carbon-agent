---
name: travel-preference-ranker
description: 基于碳排、耗时、费用与天气舒适度四维多属性效用函数 S(a|W) 对已核验出行方案排序，输出可解释得分拆解、偏好权衡说明与推荐曝光日志。
license: MIT
allowed-tools: "profile_read"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "四维偏好效用排序与曝光记录"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 已完成真实路线取证与碳排审计，需要根据用户偏好权重 `W` 对所有可行候选方案排序并确定主推荐方案。

## 何时不使用（负向排除）

- 尚无已核验候选方案或未通过 G1/G2/G3 硬门禁时禁止排序。

## 输入与输出契约

- **输入**：`candidates[]`（含 `co2_g`、`duration_s`、`cost_cny`、`comfort_score`）、`preference_weights W`、`hard_exclusions`。
- **输出**：`RankedTravelPlan`，包含按 `S(a|W)` 降序排列的方案列表、每项四维贡献拆解、主推荐理由及脱敏曝光记录。

## Harness 门禁要求

- **G5 效用一致性守卫**：主推荐方案必须严格等于 `argmax S(a|W)`，且不得包含被 `G1` 熔断或被 `hard_exclusions` 排除的方式。

## Loop 自愈规则

- 若所有候选均被硬约束过滤导致空集，不得放宽安全红线，而是返回受控澄清建议（说明冲突约束并请用户选择放宽项）。

## RSI 反思与沉淀点

- 在获得用户显式反馈后，记录用户实际采纳方案与模型首推的差异，仅用于离线效用权重校准评测。

## 参考手册

- 详见 [四维效用排序公式与一致性校验](references/utility-ranking-spec.md)。
