---
name: door-to-door-travel
description: 门到门多段联程出行规划与校验（首程接驳→城际干线→末程接驳）：执行停检缓冲与时间倒挂硬拦截、四维帕累托排序、缺实时车次标待核验不编造，返程独立求解不复制去程。
license: MIT
allowed-tools: "travel_planning, geocode, transit_route"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "门到门多段联程出行规划"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户规划跨城门到门出行（含市内首程到站、城际高铁/普速干线及目的地末程接驳），需要校验安检停检余量、末班车风险与分段碳排覆盖范围。

## 何时不使用（负向排除）

- 缺少实时车次或停检时间时，严禁编造车次号或擅自假设停检截止时间，必须标为 `车次待核验` 或 `needs_check`。

## 输入与输出契约

- **输入**：`first_mile_options[]`、`trunk_options[]`（最多 8 条直达样本）、`last_mile_options[]`。
- **输出**：分段可达性（`reachable`/`unreachable`/`needs_check`）、`first_mile_margin_min`、四维帕累托前沿标记与碳排覆盖小计。

## 参考手册

- 详见 [门到门联程停检缓冲与帕累托规范](references/multimodal-transfer-spec.md)。
