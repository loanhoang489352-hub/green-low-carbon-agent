---
name: travel-intent-intake
description: 提取出行起终点、城市消歧、日期天数、交通方式排除项与四维偏好权重，构建四元作用域信念账本 (F, B0, C(σ), W)，并在缺项时执行一次一问澄清。
license: MIT
allowed-tools: "profile_read, geocode"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "出行意图与四元信念提取"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户提出单次通勤、跨城出行或多日绿色旅游规划需求，需要结构化抽取起终点、时间窗口与硬约束。
- 多轮对话中用户追加「今天不骑车」「预算优先」「带老人小孩」等临时约束，需要区分长期画像与单次作用域。

## 何时不使用（负向排除）

- 仅查询静态环保政策条款或排放因子定义时不使用，应改用 `policy-query`。
- 家庭用电、电价、家电节能场景不使用，应改用 `energy-profile-belief-sync`。

## 输入与输出契约

- **输入**：`user_query`、历史对话上下文、已确认用户画像摘要 `profile_snapshot`、当前定位 `user_location`（可选）。
- **输出**：结构化 `TravelIntentLedger`，包含 `origin`、`destination`、`city`、`trip_days`、`hard_exclusions`（如 `no_bike`）、`preference_weights`（碳排/时长/费用/舒适）与 `missing_slots`。

## Harness 门禁要求

- **G2 四元作用域约束忠实度**：不得将单次临时排除项覆盖写入长期画像；不得在缺少出发地或目的地时擅自臆造坐标。
- 缺项遵循「一次一问」原则，明确列出 `unresolved_slots` 后暂停推进。

## Loop 自愈规则

- 城市歧义或 POI 模糊时触发有界重查（上限 `<= 2` 轮），返回候选城市列表交用户确认，禁止静默择一。

## RSI 反思与沉淀点

- 记录高频歧义地名与口语化排除表达，离线汇总为候选词典改进建议，严禁在线热改写提示词。

## 参考手册

- 详见 [四元信念账本与消歧细则](references/intent-ledger-contract.md)。
