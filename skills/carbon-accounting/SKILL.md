---
name: carbon-accounting
description: "查询碳足迹、估算日常行为排放、核对地方碳普惠凭证与积分，按需导出报告。"
allowed-tools: "carbon_behavior_quantification carbon_footprint carbon_inclusive_ledger report_export"
metadata:
  runtime-name: "carbon_accounting"
  version: "1.0.0"
  category: "carbon"
  allow-implicit-invocation: "true"
---

# 碳排量化与碳足迹核算

## 适用范围

用于日常出行、用能、生活行为的碳排估算、碳足迹账本查询、碳普惠凭证对账和报告导出。严禁编造排放因子或将情景估算伪称为实测减排。

## 工作流程

1. 估算或查询时调用 `carbon_behavior_quantification` 或 `carbon_footprint`。若要核对地方碳普惠减排量、凭证与积分，按[对账口径](references/factor-boundaries.md)调用 `carbon_inclusive_ledger`。只使用用户自愿提供的匿名记录，不要求上传账号、行程轨迹或原始凭证。
2. 明确标示排放因子来源、适用地域/年份、估算边界（如仅直接运行排放 vs 全生命周期），缺失口径保持未知，严禁填 0。
3. 需要核对因子口径与边界时按需加载[因子与边界合同](references/factor-boundaries.md)。涉及报告导出时加载[报告导出合同](references/report-export.md)。
