---
name: carbon-accounting
description: "碳足迹查询、日常行为碳排/减排量情景核算与可核对报告导出；严格区分气体、口径边界、规划估算与实测结果。"
allowed-tools: "carbon_behavior_quantification carbon_footprint report_export"
allow_implicit_invocation: true
metadata:
  runtime-name: "carbon_accounting"
  version: "1.0.0"
  category: "carbon"
---

# 碳排量化与碳足迹核算

## 适用范围

用于日常出行/用能/生活行为的碳排估算、碳足迹账本查询与合规报告导出。严禁编造排放因子或将情景估算伪称为实测减排。

## 工作流程

1. 优先调用 `carbon_behavior_quantification` 或 `carbon_footprint` 读取结构化因子与核算结果。
2. 明确标示排放因子来源、适用地域/年份、估算边界（如仅直接运行排放 vs 全生命周期），缺失口径保持未知，严禁填 0。
3. 需要核对因子口径与边界时按需加载 [因子与边界合同](references/factor-boundaries.md)；涉及报告导出时加载 [报告导出合同](references/report-export.md)。
