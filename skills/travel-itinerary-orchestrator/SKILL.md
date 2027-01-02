---
name: travel-itinerary-orchestrator
description: 面向多日跨城与城市深度游的局部依赖重算编排器，管理每日站点顺序、跨日衔接、未核验站点保留及局部变更时的最小重算，防止重置前序已确认站点。
license: MIT
allowed-tools: "travel_planning, geocode, weather"
metadata:
  version: "1.0.0"
  category: "travel"
  name-cn: "多日行程局部依赖重算编排"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户规划 2 天及以上多日行程，或在已有行程基础上替换某个景点、调整某天顺序、追加用餐/住宿站点时使用。

## 何时不使用（负向排除）

- 单次点到点通勤查询直接走 `travel-route-acquisition`，无需启动多日行程编排器。

## 输入与输出契约

- **输入**：`confirmed_days`（已确认站点序列）、`delta_edit`（局部增删改指令）、`city`、`hard_exclusions`。
- **输出**：`ItineraryDAG`，包含每日有序节点、相邻路段核验状态、需重算的受影响边集 `dirty_edges` 与未核验清单 `unverified_stops`。

## Harness 门禁要求

- **反遗忘守卫**：局部修改第 `k` 天某站点时，仅重算相邻受影响边，严禁清空或重置前序已确认站点。
- **人工确认卡点**：多日站点清单存在未核验 POI 或跨城大交通衔接时，必须暂停交用户确认后再进入最终报告生成。

## Loop 自愈规则

- 单日行程总通勤时长超过用户上限时，触发最多 2 轮基于地理聚类的站点重排；仍超限则保留前置成果并提示用户删减站点。

## RSI 反思与沉淀点

- 记录多日行程中常见的地理折返反模式，形成离线评估用例供后续编排策略优化。

## 参考手册

- 详见 [多日行程局部依赖重算规范](references/itinerary-local-recompute.md)。
