---
name: energy-planning
description: "根据家庭画像生成可执行的节能方案(节水/节电/节气),含幻觉防火墙 + 委托级别 0-3 控制,自动落今日行动卡"
allowed-tools: "household_profile energy_planner action_tracker"
metadata:
  runtime-name: "energy_planning"
  version: "1.0.0"
  category: "lifestyle"
  when_to_use: "节能 / 节能规划 / 节水 / 节电 / 节气 / 家庭能源 / 月度节能 / 环保方案 / 节省电费 / 降碳 / 减碳 / 绿色生活 / 低碳 / 节能方案 / 电费太高 / 电费高 / 水费 / 燃气费 / 月用电 / 空调温度 / 电热水器 / LED / 待机功耗 / 滴漏 / 漏气 / 保温 / 花洒 / 节能 / 节能技巧 / 家庭节能 / energy / saving / electricity / utility / power / water / gas / energy efficiency / utility bill / save energy / home energy / appliance / appliance saving / monthly bill / reduce carbon / eco home"
  allowed_tools: "household_profile energy_planner action_tracker"
  trigger_keywords: "节能 / 节能规划 / 节水 / 节电 / 节气 / 家庭能源 / 月度节能 / 环保方案 / 节省电费 / 降碳 / 减碳 / 绿色生活 / 低碳 / 节能方案 / 电费太高 / 电费高 / 水费 / 燃气费 / 月用电 / 空调温度 / 电热水器 / LED / 待机功耗 / 滴漏 / 漏气 / 保温 / 花洒 / 节能 / 节能技巧 / 家庭节能 / energy / saving / electricity / utility / power / water / gas / energy / efficiency / utility / bill / save / energy / home / energy / appliance / appliance / saving / monthly / bill / reduce / carbon / eco / home"
---

# energy_planning

> 根据家庭画像生成可执行的节能方案(节水/节电/节气),含幻觉防火墙 + 委托级别 0-3 控制,自动落今日行动卡

## When to use

触发短语:**节能 / 节能规划 / 节水 / 节电 / 节气 / 家庭能源 / 月度节能 / 环保方案 / 节省电费 / 降碳 / 减碳 / 绿色生活 / 低碳 / 节能方案 / 电费太高 / 电费高 / 水费 / 燃气费 / 月用电 / 空调温度 / 电热水器 / LED / 待机功耗 / 滴漏 / 漏气 / 保温 / 花洒 / 节能 / 节能技巧 / 家庭节能 / energy / saving / electricity / utility / power / water / gas / energy efficiency / utility bill / save energy / home energy / appliance / appliance saving / monthly bill / reduce carbon / eco home**

LLM 识别到用户消息含上述任意触发短语时,应优先选择本 Skill。

## Tools

本 Skill 组合以下工具:

- `household_profile`
- `energy_planner`
- `action_tracker`

## Category

`lifestyle`

## Version

`1.0.0`

## Notes

- 本 SKILL.md 由代码自动生成(注册时写入)
- 元数据变更后请同步更新 `src/agent/skills/builtin.py`
- 目录结构遵循 Anthropic Skills 规范:`SKILL.md` + `scripts/`(可选) + `references/`(可选)

## Host adapter

Read [the execution contract](references/execution-contract.md). This instruction package describes the existing host skill; it does not replace its Python implementation or grant new tool permissions.
