# 附录A 工程证据与复核入口

本文工程结果来自项目版本化记录及本次隔离复核。相对路径以项目根目录为起点。记录中的测试集合与运行条件分别解释，重叠组不重复累计。

E01：2026年10月22日画像与上下文修复，路径docs/operations/profile-context-repair-2026-10-22.md，支持历史组合回归和发布状态。

E02：上下文专项，docs/operations/context-pack-logic-2026-10-23.md；E03：工具专项，docs/operations/tool-runtime-logic-2026-10-23.md；E04：画像证据专项，docs/operations/profile-evidence-logic-2026-10-23.md。支持各自实现与隔离契约验证。

E05：阶段进度核查，docs/operations/project-progress-check-2026-10-29.md，复核10月28日候选与基线结果；E06：后续改造，docs/operations/deep-experience-renovation-2026-10-29.md，本文引用读取时状态“联合验收中、尚未发布”。

E07：本次隔离复核，docs/research/thesis-draft-20261029/focused-tests-final.xml。源码与测试保持原样，命令为python -m pytest tests/test_context_pack_logic_20261023.py tests/test_tool_runtime_logic_20261023.py tests/test_profile_evidence_logic_20261023.py -q，另指定独立数据、临时目录与JUnit输出，LLM_MOCK=true。初始fixture错误XML单独保留。

E08：公开知识和分块审计，docs/operations/public-kb-organization-audit-2026-10-15.md与docs/design/retrieval-and-chunking-review-2026-10-15.md。E09：架构与数据审计，docs/design/architecture-review-2026-10-22.md及architecture-data-audit-2026-10-22.md。不同日期统计属于不同快照。

材料总目录与哈希保存在source-inventory.json，关键主张映射保存在evidence-bank.md。以上属于本研究工程材料，未将其作为公开发表的学术文献处理。

# 附录B 实验记录建议字段

后续离线评测每条记录应包含：题目标识与版本、资料快照、允许证据、模型与参数、检索候选预算、实际上下文、工具模式、答案、关键论断、评分及分歧。涉及来源不足、时序冲突、约数和失败工具的情形单独标记。

多轮任务应记录：合成用户、会话与任务编号、初始条件、变更顺序、当前有效事实、旧信息禁用要求、暂停或取消状态、预期回执、最终约束满足情况。原始私人对话不进入公开材料。

用户研究另行确定知情同意、招募标准、随机化、主要终点、观察窗口、核查方式、脱落及缺失处理。实际能耗测量还需基准期、报告期、设备和服务水平、天气与人员变化、因子版本及不确定性。上述字段是拟实施协议的准备要求，不代表已有相应数据。
