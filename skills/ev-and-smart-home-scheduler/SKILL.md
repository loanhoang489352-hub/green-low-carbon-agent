---
name: ev-and-smart-home-scheduler
description: "按本地电价、光伏时段与功率余量安排连续运行的充电和家电计划。"
allowed-tools: "ev_and_smart_home_scheduler"
metadata:
  runtime-name: "ev_and_smart_home_scheduler"
  category: "lifestyle"
  version: "1.0.0"
  when_to_use: "谷电充电 / 电车充电计划 / 智能家居调度 / 家电定时 / 光伏充电 / 峰谷调度"
  allow-implicit-invocation: "true"
---

# 电车与家电分时调度

## When to use

用户要求安排电车、热水器、洗衣机等的运行时段时使用。只提供可核对的定时建议。

## 生成计划

1. 取得本地电价时段、家庭扣除其他负载后的可用功率和每台设备的运行窗口。电车需使用电表侧电量，若只知道电池容量，先核实目标荷电量和充电效率。
2. 询问是否优先光伏自用、是否有安静时段、设备能否按电量或时长停机。仅传入用户允许且可连续运行的窗口。按[参数与跨夜示例](references/usage.md)调用 `ev_and_smart_home_scheduler`。
3. 列出本地启动时间、运行分钟、目标电量、峰值负荷及估计费用。无法满足时窗或功率限制时，明确返回原因，请用户调整可用时间或需求。
4. 提醒用户在设备侧核对启停条件。输出未连接设备，不能声称已经执行。
