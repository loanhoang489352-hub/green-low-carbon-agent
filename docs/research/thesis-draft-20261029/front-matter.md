# 基于消费者偏好建模的绿色智能体设计与实现

信息管理 · 学术型硕士学位论文初稿

2026年10月

# 摘要

消费者的绿色生活决策同时受到知识、个人条件与行动准备程度影响，通用问答难以持续保留这些差异。针对低碳知识依据分散、多轮偏好容易失真和行动建议适配不足的问题，本文设计并实现基于消费者偏好建模的绿色智能体，研究可追溯知识、可修正用户状态与分阶段支持之间的连接方式。

系统以公开低碳知识库为基础，采用向量与BM25混合检索及条件重排，保留来源、地区、时间和证据状态；通过结构化主画像、图投影以及短期、工作、长期三层记忆组织消费者信息，区分确认、估计、未知与推断，并管理任务范围和最新更正；将跨理论模型的阶段概念转为可配置响应策略，在低碳出行和家庭节能场景中结合真实工具与确定性计算提供行动支持。当前兴趣更新采用有界证据累积，严格贝叶斯更新和领域微调仍为待实施研究内容。

本文采用设计科学取向开展原型构建，并结合源代码、操作记录和隔离测试分析实现状态。2026年10月29日实际复核上下文、工具运行与画像证据三组共100项测试，均通过。结果支持所覆盖的程序契约；历史知识审计记录与候选验收材料提示，证据截断、评测独立性和发布完整性仍有待完善。本文据此提出检索、记忆、画像与阶段支持的对照和消融协议，并规划真实用户研究。现有结果尚不能证明长期行为改变或实际减排。

研究形成了将领域证据、消费者状态和场景服务联结的工程原型及可复核评价路径，为绿色知识服务的个性化设计提供实现参考。后续需在冻结版本、独立标注和真实生活测量条件下，检验知识质量、偏好维护与行为支持的实际效果。

关键词：绿色智能体；消费者偏好；检索增强生成；三层记忆；用户画像；分阶段支持

# Abstract

Consumers' low-carbon decisions depend on domain knowledge, personal constraints, and readiness to act. General-purpose question answering alone provides limited support for maintaining these differences across interactions. This thesis designs and implements a green agent based on consumer preference modeling, connecting traceable knowledge, revisable user information, and stage-informed action support.

The prototype combines dense retrieval and BM25 with optional reranking over public low-carbon materials while retaining provenance and applicability information. Structured profiles, graph projections, and short-term, working, and long-term memory organize user facts and preferences. Confirmed facts, estimates, unknown values, and inferred interests are distinguished, and temporary task conditions are scoped separately from persistent information. Stage concepts from the transtheoretical model inform configurable response strategies. Travel and household-energy services combine external tools and deterministic calculations with language-based explanation. The implemented interest update uses bounded evidence accumulation; formal Bayesian updating and domain-specific encoder fine-tuning remain future work.

A design science approach guides prototype development and verification. On 29 October 2026, 100 focused tests covering context assembly, tool execution, and profile evidence passed in an isolated environment with controlled model responses. These results support the tested software contracts. Historical audits and candidate acceptance records also identify limitations in evidence truncation, evaluation independence, and release completeness. The thesis specifies controlled comparisons, ablations, and a prospective user-study protocol. It does not establish sustained behavior change or measured emission reductions.

The contribution is an implemented integration of domain evidence, consumer state, and scenario-specific support, together with a reproducible path for evaluation. Independent semantic assessment and real-world user and energy measurements are required to determine its practical effects.

Keywords: green agent; consumer preferences; retrieval-augmented generation; three-layer memory; user profiles; stage-informed support
