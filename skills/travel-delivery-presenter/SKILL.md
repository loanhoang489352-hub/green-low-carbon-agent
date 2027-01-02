---
name: travel-delivery-presenter
description: 将通过全部 6 道 Harness 门禁的低碳出行方案渲染为离线可用的交互式 HTML 报告、SVG 碳排对比图、效用权重试算滑块与高德地图路线交付物。
license: MIT
allowed-tools: "travel_planning, render_travel_report"
metadata:
  version: "2.0.0"
  category: "travel"
  name-cn: "交互式HTML报告与地图交付"
  pack-id: "low-carbon-travel-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 出行方案已完成取证、碳排审计、效用排序与人工确认卡点，需要交付结构化图文总结、离线交互式 HTML 报告与地图导航链接。

## 何时不使用（负向排除）

- 在人工确认卡点（`human_checkpoint.required=true`）未获确认前，严禁提前生成最终交付报告。
- 禁止在报告 HTML 中注入任意未审外部脚本或泄露其他用户路径。

## 输入与输出契约

- **输入**：`RankedTravelPlan`、`CarbonAuditReport`、`BehaviorClosureScaffold`、`harness_gate_summary`、`user_id`（用于用户隔离报告目录）。
- **输出**：用户隔离路径下的 `travel_plan_report.html`、脱敏摘要卡片、SVG 对比图与高德导航跳转链接。

## Harness 门禁要求

- **锁定交付门禁**：报告必须完整展示 6 道 Harness 门禁核验印章、排放因子口径来源与 `UNEXEC` 未核验项提示，且通过离线沙箱渲染检查（零大块垂直空白、零未转义 HTML）。

## Loop 自愈规则

- 若模板渲染字段缺失，降级使用明确的中文占位提示（如「待补充」），绝不渲染 `undefined`、`NaN` 或空白大卡片。

## RSI 反思与沉淀点

- 记录报告交付后的组件交互健康度（如滑块试算、`.ics` 导出可用性），离线驱动前端模板迭代。

## 参考手册

- 详见 [交互式出行报告沙箱交付规范](references/html-delivery-spec.md)。
