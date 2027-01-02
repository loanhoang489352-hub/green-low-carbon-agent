# 企业级绿色本体多跳推理与降级规范（policy-neo4j-ontology-reasoner）

## 1. 受控多跳路径

- 允许跳数上限：`max_hops <= 3`，典型路径：`City -> Province -> GridEmissionFactor(version)`、`Appliance -> EfficiencyGrade -> TradeInPolicy(year)`。
- 严格区分文本型知识（向量库）与结构化规则/约束（本体图谱）。

## 2. 熔断与本地快照降级

- Neo4j 不可达时触发 180 秒不可达熔断，切换至内存/本地确定性本体快照返回可核验规则，绝不捏造关系。
