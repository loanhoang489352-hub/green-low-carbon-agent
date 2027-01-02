---
name: regional-policy-matching
description: 按消费日期、地区、品类、能效等级与资格材料匹配 2026/2027 家电以旧换新补贴与地方碳普惠政策，输出三态标注（待核验/已过期/需满足地区条件）与权威来源，禁用必得措辞。
license: MIT
allowed-tools: "policy_query, subsidy_matcher"
metadata:
  version: "1.0.0"
  category: "policy"
  name-cn: "跨年地区政策时效与资格匹配"
  pack-id: "green-policy-audit-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户咨询 2026 历史回放或 2027 最新家电以旧换新国补、省级/市级实施细则与个人申领资格条件。

## 何时不使用（负向排除）

- 禁止将已过期的 2026 规则静默套用于 2027 年消费日期；禁止在缺少地区实施文件或资格材料时承诺「必得」「必领」。

## 输入与输出契约

- **输入**：`purchase_date`（上海时区口径）、`jurisdiction`、`category`、`grade`、`price`、`rule_version`（可选）、`eligibility_materials`。
- **输出**：`rule_status`、`policy_state_label`（`待核验`/`已过期`/`需满足地区条件`）、`certain_subsidy_cny`（过期或未核验为 `0`）、`missing_reasons[]`、`source` 与 `updated_at`。

## 参考手册

- 详见 [2026/2027 补贴时效与三态标注规范](references/policy-validity-states.md)。
