---
name: travel-route-acquisition
description: 调用高德地图与实况气象接口获取步行、骑行、公交地铁、驾车/网约车多方式路线、距离耗时、票价与实时天气，执行极端天气骑行安全熔断。
license: MIT
allowed-tools: "travel_planning, weather, geocode, transit_route"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "高德/天气多方式路线取证"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 已明确起终点与城市，需要拉取真实多方式路线、耗时、距离、票价与实况天气作为后续碳排核算与排序依据。

## 何时不使用（负向排除）

- 缺少起终点或城市消歧尚未完成时禁止盲目调用，应先执行 `travel-intent-intake`。
- 禁止在无真实接口返回时编造距离、耗时或天气数据。

## 输入与输出契约

- **输入**：`origin`、`destination`、`city`、`hard_exclusions`、`departure_time`（可选）。
- **输出**：`RouteEvidenceBundle`，包含各交通方式 `distance_m`、`duration_s`、`cost_cny`、`transit_segments`、`weather_snapshot` 与 `unexec_modes`（未核验方式清单）。

## Harness 门禁要求

- **G1 极端天气安全守卫**：遇暴雨、暴雪、雷暴、大风（>=7级）或高温预警（>=37℃）时自动熔断骑行推荐并标注天气原因。
- **G4 短距步行优先守卫**：直线/步行距离 `<= 500m` 时优先保留步行方案，避免推荐无意义的短途打车。

## Loop 自愈规则

- 遇到高德 API 瞬态超时或限流，允许有界重试（最多 2 次，带退避与状态指纹防死循环）；仍失败则标记 `UNEXEC` 并保留已成功拉取的方式，严禁填 0 伪造。

## RSI 反思与沉淀点

- 区分基建瞬态故障（5xx/超时）与地名解析失败：瞬态故障严禁沉淀为业务改写规则。

## 参考手册

- 详见 [路线取证与极端天气熔断规范](references/route-weather-gate.md)。
