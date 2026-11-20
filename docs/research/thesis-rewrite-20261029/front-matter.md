# 摘要

绿色低碳生活决策涉及环境知识、消费者偏好、现实约束与行为准备程度之间的协调。通用问答系统可以提供信息，却难以持续保留用户条件，也容易混淆相关知识与足以支持具体建议的证据。围绕上述问题，本文设计并实现基于消费者偏好建模的绿色智能体，研究领域知识、三层记忆、动态画像与阶段干预机制在个性化知识服务中的衔接方式。

本文以跨理论阶段模型、计划行为理论与详尽可能性模型为理论基础，从知识组织、用户建模和行动支持三个方面展开设计。首先，构建绿色低碳多源知识组织方案，通过正文预处理、元数据、语义向量与BM25混合召回及可选重排序连接领域资料与回答生成；其次，以结构化主画像保存确认事实，保留来源、状态、期间、单位与修订，通过短期、工作和长期记忆管理会话、任务与跨会话信息，并支持更正、拒绝和未知状态；再次，将五阶段行为准备程度映射为可配置的支持重点、行动复杂度与表达策略，结合家庭节能和低碳出行等场景提供具体服务。论文依照开题方案讨论贝叶斯动态学习模型，同时区分其设计推导与当前有界证据积累的实现状态。

原型采用服务端业务编排、检索与资料服务、受控工具运行及浏览器交互相结合的架构。实验使用独立数据目录、合成账户和受控模型，覆盖上下文、工具运行、画像证据、偏好领域、阶段策略、检索接口、重排和节能数值守卫八组，共187项检查，其中186项通过、1项静态检查失败。补充组件探针观察到，连续三次相同主题输入后兴趣分数由0.3增加到0.6和约0.9，新进程读取保持一致，另一账户独立更新；五种阶段产生五种不同提示，但建议入口仅形成三类列表。对失败和差异的代码分析表明，阶段字段合并位于包装方法调用的实现函数中，仍需逐分支核查，通用建议优先截取也会削弱阶段差异。

研究形成了连接领域证据、可修正消费者状态与阶段支持的原型，以及可复核的工程实验材料。现有结果支持已测试范围内的信息保真、状态维护与执行规则，并揭示了局部配置与实际呈现之间的差距。独立语义评价与自然人持续行为数据尚未形成，本文据此明确后续研究条件，为绿色生活知识服务的个性化设计与实证评价提供基础。

关键词：绿色智能体；消费者偏好建模；检索增强生成；三层记忆；动态用户画像；分阶段行为干预

# Abstract

Green and low-carbon decisions involve environmental knowledge, consumer preferences, practical constraints, and readiness to act. Sustained personalization requires revisable user information and evidence supporting specific recommendations. This thesis designs and implements a green agent connecting domain knowledge, layered memory, dynamic profiles, and stage-informed support.

Drawing on the transtheoretical model, the theory of planned behavior, and the elaboration likelihood model, the design combines multi-source knowledge processing, provenance metadata, dense and BM25 retrieval, and optional reranking. Structured profiles preserve facts, sources, status, units, periods, and revisions. Short-term, working, and long-term memory manage conversational history, task conditions, and persistent information. Five readiness stages inform support priorities and communication strategies. Household-energy and travel services connect these components to practical tasks. The proposed Bayesian formulation is distinguished from the implemented bounded evidence accumulation.

The prototype integrates orchestration, retrieval, profile services, controlled tool execution, and a browser interface. An isolated experiment with synthetic accounts and controlled model responses covered 187 checks in eight groups: 186 passed and one static check failed. A supplementary probe observed interest scores of 0.3, 0.6, and approximately 0.9 after repeated topic inputs. A new process retrieved the same state, while another account updated independently. Five stage configurations produced five distinct prompts but only three distinct suggestion lists. Analysis located strategy merging inside the implementation method called by the wrapper; early return paths still require separate verification. Generic suggestions preceding stage-specific entries also reduced visible differences.

The study integrates traceable domain evidence, revisable consumer state, and stage-informed support with reproducible engineering evidence. Results support the tested information-preservation and state-management rules and reveal gaps between configured strategies and visible output. Independent semantic evaluation and longitudinal human behavior data remain future work.

Keywords: green agent; consumer preference modeling; retrieval-augmented generation; three-layer memory; dynamic user profiles; stage-informed intervention
