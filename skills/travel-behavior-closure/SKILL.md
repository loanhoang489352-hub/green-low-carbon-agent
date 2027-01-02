---
name: travel-behavior-closure
description: 结合跨理论模型 TTM 五阶段脚手架与 Gollwitzer If-Then 执行意图，为低碳出行推荐生成情境化行动提醒、六类障碍即时替代方案与可选 .ics 日历闭环。
license: MIT
allowed-tools: "ics_action_reminder, profile_read"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "TTM阶段与If-Then行动闭环"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 出行方案已完成排序，需要缩小「低碳意愿—实际行动」落差，提供具体可执行的时间触发器、遇阻自救预案与可选日历提醒。

## 何时不使用（负向排除）

- 用户仅询问客观距离或单次临时查路且明确表示不需要行动建议时，可按轻量模式跳过冗长脚手架。
- 严禁未经用户同意自动写入长期画像或代表用户发送外部消息。

## 输入与输出契约

- **输入**：`RankedTravelPlan`、`ttm_stage`（前意向/意向/准备/行动/维持）、`barrier_hints`（时间紧/天气突变/携物/换乘复杂等）。
- **输出**：`BehaviorClosureScaffold`，包含 `if_then_plan`、`fallback_rescue`（遇阻替代）、`ics_payload`（可选）与低打扰复盘提示。

## Harness 门禁要求

- **G6 行为脚手架完整性守卫**：`If-Then` 语句必须包含明确情境触发器（时间/地点/天气）与具体可执行动作，禁止空泛口号。

## Loop 自愈规则

- 若用户反馈当前行动门槛过高（如「赶不上早班公交」），自动降阶提供更低阻力替代方案（如「提前一班地铁或地铁+末段步行」）。

## RSI 反思与沉淀点

- 汇总用户主动点击的障碍自救类型，离线用于优化 TTM 阶段脚手架模板，不在线修改个人策略。

## 参考手册

- 详见 [TTM 五阶段与 If-Then 出行闭环指南](references/ttm-if-then-closure.md)。
