---
name: policy-query
description: "查询和解读低碳环保相关政策，为用户提供专业的政策解读"
allowed-tools: "policy_query"
metadata:
  runtime-name: "policy_query"
  version: "1.0.0"
  category: "policy"
  when_to_use: "政策 / 法规 / 条例 / 补贴 / 碳交易 / 配额 / ccer / cbam / 碳市场 / 监管 / 申报 / 意见 / 通知 / 标准 / 指南 / 办法 / 要求 / 规定 / 低碳补贴 / 激励 / 扶持 / 减排方法学 / 试点 / 清单 / 名录 / policy / regulation / law / subsidy / incentive / ccer / cbam / carbon market / compliance / carbon trade / allowance / carbon neutrality / emissions cap / emission standard / rule / directive / agreement / legislation"
  allowed_tools: "policy_query"
  trigger_keywords: "政策 / 法规 / 条例 / 补贴 / 碳交易 / 配额 / ccer / cbam / 碳市场 / 监管 / 申报 / 意见 / 通知 / 标准 / 指南 / 办法 / 要求 / 规定 / 低碳补贴 / 激励 / 扶持 / 减排方法学 / 试点 / 清单 / 名录 / policy / regulation / law / subsidy / incentive / ccer / cbam / carbon / market / compliance / carbon / trade / allowance / carbon / neutrality / emissions / cap / emission / standard / rule / directive / agreement / legislation"
---

# policy_query

> 查询和解读低碳环保相关政策，为用户提供专业的政策解读

## When to use

触发短语:**政策 / 法规 / 条例 / 补贴 / 碳交易 / 配额 / ccer / cbam / 碳市场 / 监管 / 申报 / 意见 / 通知 / 标准 / 指南 / 办法 / 要求 / 规定 / 低碳补贴 / 激励 / 扶持 / 减排方法学 / 试点 / 清单 / 名录 / policy / regulation / law / subsidy / incentive / ccer / cbam / carbon market / compliance / carbon trade / allowance / carbon neutrality / emissions cap / emission standard / rule / directive / agreement / legislation**

LLM 识别到用户消息含上述任意触发短语时,应优先选择本 Skill。

## Tools

本 Skill 组合以下工具:

- `policy_query`

## Category

`policy`

## Version

`1.0.0`

## Notes

- 本 SKILL.md 由代码自动生成(注册时写入)
- 元数据变更后请同步更新 `src/agent/skills/builtin.py`
- 目录结构遵循 Anthropic Skills 规范:`SKILL.md` + `scripts/`(可选) + `references/`(可选)

## Host adapter

Read [the execution contract](references/execution-contract.md). This instruction package describes the existing host skill; it does not replace its Python implementation or grant new tool permissions.
