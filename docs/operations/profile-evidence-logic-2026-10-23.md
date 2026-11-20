# 家庭画像解释证据合同优化记录（2026-10-23）

状态：已实现、隔离专项已验证；本协作任务未部署、未写生产数据。联合发布状态由主任务记录。

依据：[逻辑优化实施方案](../design/logic-optimization-2026-10-23.md)第 2 项，以及[架构审查](../design/architecture-review-2026-10-22.md)。基线由主任务在 `.dev-run/logic-optimization-20261023/` 留存。本记录中的数量、账号及时间均为合成测试数据。

## 实际改动

- `src/agent/context_builder.py`：从当前 SQLite 主画像 JSON 重建家庭图投影，移除原图同字段及 `home_energy` 分域的重复旧投影，避免旧置信度阻止新值或模型同时看到相互冲突的旧值。旧基础表单的地区/可确定家庭人数仍作兼容回退，缺少匹配证据时明确标为未确认。
- 只有证据值与当前值严格类型和值匹配时，才沿用其来源、状态、置信度、期间和观察/确认时间；主画像 `updated_at` 作为投影修订号。约数保留 `status=estimated/estimated=true`。缺失、非法或不匹配置信度不再自动写成 `1.0`。数值 `False` 与 `0` 不互认。
- `unknown/skipped/missing` 输出空值，不从过期图恢复为精确数值。较新的有时间记录的未知/跳过回答可以撤下旧数值投影；后来的明确确认可重新生效。时间无法可靠比较时，不凭旧时钟撤下当前明确事实。
- `src/user_profile/profile_graph.py`：`add_household_fact` 增加可选证据参数与权威投影标志，保留旧位置参数兼容；同置信度明确更正替换旧值；普通低置信度候选仍不能覆盖较高候选；同步更新 NetworkX 节点和边权重。图序列化/反序列化保留新元数据。
- `BuiltContext` 稳定排序，优先保留家庭事实；截断按完整事实行进行，标记计入字符预算，避免只留数值而截掉约数/来源标签。保留原有 PII 黑名单与值处理，并递归处理列表/对象值中的 PII。
- 经主集成要求补充 `src/user_profile/domains.py`，先另存基线 `baseline/src/user_profile/domains-profile-evidence-before.py`（原 SHA256 `07ae8dc224232968ad69368ff69bc35c352680f3fadfdf8e159a3312c488f22a`）并补方案。`profile_memory_context` 保持 `confirmed/estimates` 旧结构，增加分域 `fact_evidence` 与 `intake_answers`，将单位、期间、置信度、状态、时间与主画像修订交给统一上下文；未知/跳过不再退回 missing，旧值不匹配的置信度/时间不继续携带。

以上是解释输入投影修复，不是把所有历史 SQLite 图表字段重新迁移，也不是改变确定性计算因子、模型或检索参数。

## 验证与实验设置

Python：项目 `.venv` 的 Python 3.14.3。`DATA_DIR`、`TMP`、`TEMP` 和 pytest `--basetemp` 均位于工作区 `.dev-run/logic-optimization-20261023/` 内；`LLM_MOCK=true`。真实 SQLite 主画像、真实图投影及真实 `LLMReasoner.explain` 提示组装，模型接口使用捕获请求的 Mock；没有外部 API 调用。

新增 `tests/test_profile_evidence_logic_20261023.py` 共 26 项，覆盖约数/期间/来源/置信度/修订的最终请求输入、明确更正与陈旧图冲突、未知/跳过、值类型、旧数据兼容、PII、完整事实预算及分域工作记忆快照兼容。联合执行：

```powershell
$env:DATA_DIR='D:\green-agent\.dev-run\logic-optimization-20261023\profile-evidence-data'
$env:TMP='D:\green-agent\.dev-run\logic-optimization-20261023\profile-evidence-tmp'
$env:TEMP=$env:TMP
$env:LLM_MOCK='true'
& .\.venv\Scripts\python.exe -m pytest tests/test_profile_evidence_logic_20261023.py tests/test_context_builder.py tests/test_step3_integration.py tests/test_llm_reasoner.py tests/test_profile_context_facts_20261022.py tests/test_structured_profile_graph.py tests/test_profile_memory_evidence.py tests/test_p4c_profile_graph.py tests/test_profile_domains.py -q --basetemp='D:\green-agent\.dev-run\logic-optimization-20261023\profile-evidence-pytest-domains-final' --junitxml='.dev-run/logic-optimization-20261023/profile-evidence-results.xml'
```

结果：**198 passed，6 个既有 `datetime.utcnow` 弃用警告，退出码 0，pytest 计时 10.42 秒**。JUnit 证据见 [profile-evidence-results.xml](evidence/logic-20261023/profile-evidence-results.xml)。扩围前 158 项已通过；第一次新增 NaN 用例在写主画像时被既有 `allow_nan=False` 正确拒绝，故改为旧图序列化边界用例，没有放宽主画像 JSON 规则。扩围时一次误写不存在的 `tests/test_wiki_store.py`，收集阶段退出、没有运行用例；修正为实际文件后重新验证。最终样本不代表真实用户多轮准确率。

补跑 `tests/test_llm_wiki_store.py tests/test_profile_wiki.py tests/test_wiki_retrieval_store_integration.py tests/test_wiki_synthesis.py tests/test_wiki_edits.py`，使用同样隔离环境和 `--basetemp=...\profile-evidence-wiki-pytest`：**64 passed，退出码 0，14.96 秒**。[Wiki 回归 JUnit](evidence/logic-20261023/profile-evidence-wiki-results.xml)。两个最终组不重叠，共 262 项通过；未计入之前重复执行的组数。

## 回退、限制与交接

回退仅恢复本次三个代码文件的逐文件基线，不动用户数据库。主任务需将三文件加入明确发布清单、执行整体专项回归并更新项目记忆索引。`core.py`、生产服务、模型密钥、公共 RAG、知识源和前端没有由本协作任务修改。

字符配额仍可能省略部分完整事实，提示有截断标记；不能因此宣称模型看到了所有家庭资料。新证据投影是本次调用的当前事实视图，不替代完整证据历史或可靠任务队列。
