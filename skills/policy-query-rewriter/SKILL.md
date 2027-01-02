---
name: policy-query-rewriter
description: 将用户口语化环保与电价提问归一化为标准政策术语、地区实体、年份口径与多子查询集合，识别潜在跨口径冲突并在缺省地区/年份时标注待澄清项。
license: MIT
allowed-tools: "policy_query"
metadata:
  version: "1.0.0"
  category: "policy"
  name-cn: "口语归一化与多子查询改写"
  pack-id: "green-policy-audit-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户以口语化方式咨询电网排放因子、居民阶梯峰谷电价、以旧换新国补、新国标能效或碳普惠规则，需要规范化实体与拆分多子查询以提升召回率。

## 何时不使用（负向排除）

- 实时高德路线规划或天气查询不使用，应交由出行技能包处理。
- 禁止在改写阶段擅自补充用户未提及的省份、购置年份或补贴资格结论。

## 输入与输出契约

- **输入**：`raw_query`、`user_region_hint`（可选）、`as_of_date`。
- **输出**：`RewrittenPolicyQuery`，包含 `normalized_query`、`sub_queries[]`（`<= 4`）、`detected_entities`（`region`/`year`/`category`/`energy_type`）与 `missing_context[]`。

## 失败示例（边界约束）

- **反例 1（越权补全地区）**：用户问「今年空调国补多少钱」，改写器擅自补为「北京市 2026 年一级空调必得 2000 元」-> **违规**；正确做法为保留 `region=None`、`year=2027`，标注 `missing_context=["region","grade"]`。
- **反例 2（跨口径混淆）**：用户问「省 1 吨水减多少电碳排」，必须识别水费与电网碳排边界冲突，交由下游门禁拒答。

## Harness 门禁要求

- 改写结果严格只读，不产生任何状态写入或外部联网请求。

## 参考手册

- 详见 [口语归一化与子查询改写细则](references/query-rewrite-rules.md)。
