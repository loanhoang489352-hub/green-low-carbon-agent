---
name: policy-neo4j-ontology-reasoner
description: 调用企业级绿色本体图谱执行多跳推理（省市→电网区域→排放因子版本→阶梯峰谷电价→家电国补条件），在 Neo4j 不可达时确定性降级至本地只读本体快照。
license: MIT
allowed-tools: "ontology_reasoner, policy_query"
metadata:
  version: "2.0.0"
  category: "policy"
  name-cn: "Neo4j企业级本体多跳推理"
  pack-id: "green-policy-audit-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 需要跨实体多跳关联推理（例如：用户所在城市 -> 所属省级电网 -> 2023/2024 排放因子版本差异 -> 分时电价与补贴联动）时使用。

## 何时不使用（负向排除）

- 禁止在推理链路执行任意 Cypher 写操作（`CREATE/MERGE/DELETE/SET`）；只读查询限定于受控白名单模板。

## 输入与输出契约

- **输入**：`entities[]`、`domain_scope`（`policy`/`energy`/`travel`/`behavior`）、`max_hops`（`<= 3`）。
- **输出**：`OntologyInferenceTrace`，包含 `matched_nodes[]`、`inference_paths[]`、`degraded_to_local_snapshot` 标志与 `provenance_refs[]`。

## 失败示例（边界约束）

- **反例（死依赖阻塞或伪造关系）**：Neo4j 连接超时时不得无限阻塞请求或伪造不存在的图谱边，必须在熔断窗口内平滑降级至本地确定性本体快照并如实标注。

## Harness 门禁要求

- **锁定只读门禁**：推理器仅具只读权限，严禁接受外部未参数化 Cypher 拼接。

## 参考手册

- 详见 [企业级绿色本体多跳推理与降级规范](references/ontology-multihop-rules.md)。
