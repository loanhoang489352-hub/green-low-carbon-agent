---
name: policy-3way-rrf-retriever
description: 基于向量召回、BM25 倒排检索与改写子查询三路 RRF 融合，从权威双碳政策与排放因子知识库抽取 560 字查询中心证据窗并保留文档来源与生效日期。
license: MIT
allowed-tools: "policy_query"
metadata:
  version: "1.0.0"
  category: "policy"
  name-cn: "向量+倒排BM25+改写三路RRF召回"
  pack-id: "green-policy-audit-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 已完成问题归一化与实体识别，需要从本地权威知识库（`curated_v2/` 与 `green_agent_knowledge`）检索可溯源的政策条款、电价表与排放因子原文片段。

## 何时不使用（负向排除）

- 禁止通过联网爬取未审网页替代本地权威知识库；禁止在零命中时编造条款编号或数值。

## 输入与输出契约

- **输入**：`RewrittenPolicyQuery`、`top_k`（默认 `<= 6`）、`min_authority_tier`。
- **输出**：`RrfEvidenceList`，每条包含 `doc_id`、`authority_tier`（A/B）、`published_at`、`excerpt_560`、`rrf_score` 与 `source_path`。

## 失败示例（边界约束）

- **反例（零命中臆造）**：检索某小众县级补贴返回空列表时，严禁凭模型记忆输出「补贴 15% 上限 1500 元」，必须返回 `evidence_count=0` 并触发下游诚实降级。

## Harness 门禁要求

- **P1 权威溯源门禁**：所有返回片段必须携带可验证的 `doc_id`、`source_path` 与发布年份。

## 参考手册

- 详见 [三路 RRF 召回与证据窗契约](references/rrf-retrieval-contract.md)。
