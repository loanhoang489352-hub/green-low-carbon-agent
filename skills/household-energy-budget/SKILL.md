---
name: household-energy-budget
description: "合并成员自愿提供的匿名用量打卡，核对月度电水气目标、缺报和异常用量。"
allowed-tools: "household_energy_budget"
metadata:
  runtime-name: "household_energy_budget"
  category: "lifestyle"
  version: "1.0.0"
  when_to_use: "家庭能源预算 / 水电气预算 / 家庭协作打卡 / 用电预算 / 家庭用量复盘"
  allow-implicit-invocation: "true"
---

# 家庭能源协作预算

## When to use

家庭成员需要共用一份月度电水气目标、合并打卡或复盘超支时使用。采用离线汇总，不跨账户读取、自动共享或持久保存。

## 预算与复盘

1. 确认参与人自愿提供数据。只用临时代号，共用同一统计月份、截止日与目标。可指定家庭日限额作为异常提醒依据。
2. 将成员整理的分日增量按[匿名打卡格式](references/usage.md)合并后调用 `household_energy_budget`。同一用量的不同副本使用相同编号。冲突时退回核对。
3. 分别报告电、水、气的已报用量、剩余额度、缺报天数、异常日期和成员打卡次数。部分记录时先补缺，再讨论月末趋势。
4. 输出一份无姓名的家庭共用摘要，交由用户决定是否分享。下次复盘需带上本月之前的打卡清单。
