---
name: energy-interactive-reporter
description: 将家庭节能诊断、utility_v2 效用堆叠条形图、偏好权重试算滑块、阶梯峰谷电价与国补模拟器及 If-Then 行动卡渲染为离线沙箱审校通过的交互式 HTML 报告。
license: MIT
allowed-tools: "energy_planning, render_energy_report"
metadata:
  version: "2.0.0"
  category: "energy"
  name-cn: "沙箱交互式家庭节能HTML报告引擎"
  pack-id: "household-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 家庭节能方案已完成基线盘点、电价国补核验、效用排序与人工确认卡点，需要生成离线可交互、可导出行动提醒的 HTML 节能报告。

## 何时不使用（负向排除）

- 人工确认卡点（`human_checkpoint.required=true`）未确认前禁止直接签发最终报告。
- 严禁在 HTML 报告中嵌入外部未审脚本或跨用户访问路径。

## 输入与输出契约

- **输入**：`UtilityV2Ranking`、`FeasibleActionPool`、`TariffSubsidyEvidence`、`EnergyBehaviorClosure`、`user_id`。
- **输出**：用户隔离目录下的 `energy_plan_report.html`、脱敏摘要卡与 `.ics` 导出载荷。

## Harness 门禁要求

- **锁定交付门禁**：报告必须完整呈现 `estimated=true` 区间假设、A/B 级政策与因子溯源、舒适优先软降权透明池，以及自适应高度无空白排版。

## Loop 自愈规则

- 若某类能源账单（如水费/燃气费）为空，对应区块渲染清晰占位说明（「暂未提供燃气账单，已保持空缺不估猜」），杜绝空盒子大块留白。

## RSI 反思与沉淀点

- 离线记录报告生成后的沙箱结构审计通过率与零空白校验结果，保障版本回归稳定。

## 参考手册

- 详见 [沙箱交互式家庭节能 HTML 报告交付规范](references/energy-html-report-spec.md)。
