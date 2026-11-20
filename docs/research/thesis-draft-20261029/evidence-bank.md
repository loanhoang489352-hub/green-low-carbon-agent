# 论文主张与材料依据

日期：2026-10-29。材料盘点见source-inventory.json（669个代码/文档/测试/配置等文件；盘点不代表逐字阅读全部文件）。本轮重点读取开题全文、PROJECT_MEMORY、架构、检索审计及10月15—29日相关设计和实施记录，并检查相应源码。

## 中心论点与术语

本文构建面向绿色生活知识与行动支持的工程原型，将可追溯公共证据、可修正消费者状态与阶段策略连接起来；现有隔离工程测试支持所覆盖契约，不支持用户长期行为、实测节能或算法优越性。

固定术语：检索增强生成RAG；跨理论模型TTM；计划行为理论TPB；详尽可能性模型ELM；短期/工作/长期记忆；主画像；派生Wiki；确认/估计/未知/跳过；有界证据累积；工作区实现/专项验证/联合验收/已发布。

## 关键主张

- C01 混合单体及多条业务/模型路径：`src/agent/core.py`，`docs/design/architecture-review-2026-10-22.md`；属于源码/审查，不能说所有请求走LangGraph。
- C02 混合检索：`src/rag/retriever.py:270`、`rag_engine.py:490`；原始分数0.6/0.4加权，未统一校准，不能称最优或自适应融合。
- C03 分块与模型：`src/rag/rag_engine.py:359`；标题+1200/150字符切分，预训练多语MiniLM；无领域微调证据。
- C04 来源等级：`src/knowledge/ontology.py:61`；元数据富化与分级，不代表逐条语义和政策有效性核实完成。
- C05 画像学习：`src/user_profile/dynamic_updater.py:246`、`learning_store.py:25`；关键词分数与bounded add，不是Beta后验。
- C06 阶段策略：`src/user_profile/user_profile.py:675`起；策略字段存在，尚非验证量表，不把建议强度当定时频率。
- C07 三层记忆：`src/memory/short_term.py`、`working.py`、`long_term.py`、`consolidation.py:154`；短→工作和短→长均存在，中等重要内容可摘要；不是强制串行，也不是多模态实证。
- C08 证据原子投影：`src/agent/context_pack.py:204`及E02/E04；字符上限与完整字段保留已实现，字符串归属仍依赖reader。不是token硬上限或提示注入绝对防护。
- C09 家庭估计：`src/agent/energy/planner.py:379`；计算字段由代码与模板生成，source_ref≠每个参数充分有效，实际收益未测。
- C10 图检索：`src/rag/graphrag.py`和E09；共现/规则结构不能当事实本体因果图，家庭解释KG空不等于计算失效。
- C11 工具契约：`src/agent/tool_dispatcher.py:143`、`tool_runtime.py:24`及E03；有界软超时，不能强杀线程，不保证持久恢复。
- C12 本轮复核：E07，100 pass/4警告/7.55秒；不是100道问答或在线P95。
- C13 发布：E05、E06截至读取记录未完整发布；不能只按release目录名判断日期。后续并行任务更新不自动纳入已冻结论文证据。
- C14 衰减静态分析：`src/memory/long_term.py:528`按现值复乘days_since_last_access，重复调度存在累计风险；本文只描述一次调用，并将全时段一致性列为待测，无实测故障率。

## 工程证据编号

- E01：`docs/operations/profile-context-repair-2026-10-22.md`。历史528=525通过/3跳过，Edge9组；已有发布记录。
- E02：`docs/operations/context-pack-logic-2026-10-23.md`。30通过与最终19有重叠。
- E03：`docs/operations/tool-runtime-logic-2026-10-23.md`。92通过/3排除；当时专项非发布。
- E04：`docs/operations/profile-evidence-logic-2026-10-23.md`。198+64两组不重叠。
- E05：`docs/operations/project-progress-check-2026-10-29.md`、10月28日出行/家庭/手机专项及其candidate XML。历史1153=1124/25/4。
- E06：`docs/operations/deep-experience-renovation-2026-10-29.md`。读取时联合验收中未发布，新候选1170=1159/6/5，6项另一因子版本契约不同，调整后最终结果未补。
- E07：本目录`focused-tests.xml`与`focused-tests-final.xml`。本轮先60pass/40fixture error，创建父临时目录后原样100pass/4warnings/7.55s，源码与测试不改。
- E08：`docs/operations/public-kb-organization-audit-2026-10-15.md`、`docs/design/retrieval-and-chunking-review-2026-10-15.md`。819块465超长是历史快照。
- E09：`docs/design/architecture-data-audit-2026-10-22.md`及`architecture-review-2026-10-22.md`。835索引/空家庭KG/截断与评测问题，快照不外推当前比例。

## 开题到初稿的对应与修正

- 保留题名、信息管理学硕定位与六章结构，用户已确认。
- 知识库/混合RAG→第3章；画像/三层记忆/TTM→第4章；集成/工程验证/实验协议→第5章。
- “首次深度整合”改有范围的工程整合，无穷尽新颖性证据。
- “多模态记忆”改三层文本/结构化记忆；“贝叶斯算法已实现”改未实施对照；“领域微调”“自适应α”改研究方向。
- 开题将DPR归Lewis、将RecUserSim当可持续消费干预实证等错误不沿用。正文用Karpukhin原始论文；不把用户模拟器当真实绿色行为证据。
- 旧统计40%居民占比、意愿转化30—40%、蚂蚁森林最新规模未核实，不在初稿复述。
- 人体实验/功效/招募/问卷/实际减排无数据，正文给前瞻协议，不造结果或伪造显著性。

## 章节论证安排

第1章从具体生活决策转向信息管理问题，文献按机制而非作者排序；第2章分清理论解释和系统测量；第3章说明证据链与检索真实参数；第4章说明更新/冲突/范围；第5章区分历史、新复核和未来实验；第6章结论只回收已有实现与契约证据。
