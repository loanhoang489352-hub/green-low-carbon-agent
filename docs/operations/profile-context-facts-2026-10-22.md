# 画像事实提取与估算语义实施记录

日期：2026-10-22。设计入口：`docs/design/profile-context-facts-2026-10-22.md`，主实施方案：`docs/design/profile-context-implementation-2026-10-22.md`。

## 本专项已实现

- `src/user_profile/domain_mining.py`：明确自述连续多字段；账单/面积/通勤距离/淋浴量等数量近似值，保留`status=estimated/estimated=true/source/period`。近似不确定设备所有权不自动确认；假设、提问、第三方、历史、未来计划、明确否定、数值范围歧义保持保护。明确“不用燃气”为false；有燃气设备与直接使用燃气为true。年费不静默塞入月费，未给周期的自由文本账单也不猜月度。
- 新增纯接口`extract_household_patch(text)`，合并基础解析的family_size/city/priority及分域的家庭字段；无当前槽位时不解释裸数字。保留既有设备ID，核心合并层负责规范化展示。
- `src/user_profile/conversation_facts.py`：回执保留saved/updated_fields/candidate_count/memory_snapshot，增加status=saved/unchanged与持久化updated_at revision；事务失败仍抛错，不返回虚假成功。
- `src/user_profile/domains.py`：补齐家庭字段与估算/周期/来源时间；确认快照与estimates明确分开。
- `src/agent/energy/personalization.py`：`remember_confirmed`新增可选keyword `source_text`、`evidence_by_field`。同值重放未给新来源时不将estimated升级精确确认；新的明确精确自述可以更正。家庭摘要新增fields数组和revision，保留旧字段；0/false显示，约数文字加“约”。
- `src/user_profile/graph_store.py`：家庭旧节点和分域节点均保留estimated，节点携带周期，避免一边confirmed一边estimated。
- `src/user_profile/wiki_store.py`：投影不将chat_explicit约数强制confirmed；状态、周期参与语义修订，页面标“用户提供的约数”。
- `src/user_profile/wiki_synthesis.py`：estimated引用可用“约/大概/估算”等保留近似；含unconfirmed/inferred引用仍必须沿用原严格不确定性词，不能通过“约”绕过。
- `tests/test_profile_context_facts_20261022.py`：28项构造/隔离用例，不包含真实用户数据或真实模型调用。

## 验证记录

所有命令均先在进程内设置 `DATA_DIR=D:\green-agent\.dev-run\profile-context-20261022\facts-test-data` 和 `PYTHONUTF8=1`；manager、Wiki另使用pytest独立临时路径。

1. 首次默认临时目录无法创建，3个fixture错误，未进入业务测试。改用工作区显式`--basetemp`后继续。
2. 首批64项中63通过，1项新增测试误用Wiki接口`success/get_page`；按真实`ok/read_page`修正测试，未为通过而改变业务API。
3. 完整专项组合命令：

```powershell
.venv\Scripts\python.exe -m pytest tests/test_profile_context_facts_20261022.py tests/test_profile_domains.py tests/test_profile_wiki.py tests/test_energy_personalization.py tests/test_profile_atomic_writes.py tests/test_structured_profile_graph.py tests/test_llm_wiki_store.py tests/test_wiki_synthesis.py tests/test_wiki_retrieval_store_integration.py -q --disable-warnings --maxfail=3 --basetemp=.dev-run/profile-context-20261022/pytest-facts-final
```

结果：**133 passed，4 warnings，19.75s**。warnings来自已有依赖/配置，不将其计为新功能证明。

4. 最后收紧第三方/历史分句上下文继承后，针对性重跑：

```powershell
.venv\Scripts\python.exe -m pytest tests/test_profile_context_facts_20261022.py tests/test_profile_domains.py -q --disable-warnings --maxfail=2 --basetemp=.dev-run/profile-context-20261022/pytest-facts-guards
```

结果：**63 passed，3.79s**。与前一组合有重叠，不能合计为196个独立测试。

## 集成契约和限制

- 失败可抛异常，主集成需捕获并在`personalization_info.profile_commit`报告failed；unchanged且saved=false不等于提交失败。完整本轮收据聚合由主任务的trace上下文负责。
- `remember_confirmed`只承接已通过事实/槽位验证的typed patch；`source_text`用于估算元数据，不是替代权限、假设或年度周期校验的万能入口。核心不要把原任务重放文本再次作为新事实。
- 自由文本账单需明确月度，元/期不明时不自动折算。当前数量为单值近似，未新增区间估算模型，也未支持任意中文金额解析；无法确定时仍应澄清。
- estimated反映用户数量的近似属性；source及提取confidence不代表经测量校准的误差带，未声称统计置信区间。
- 图谱现有历史证据表仍用原schema的值/来源/状态；周期保留在主画像证据、投影节点与Wiki修订中，未新增历史period列。
- 字段提取和回执、Graph/Wiki专项已验证；整段聊天、动态队列、UI、防迟到、真实路由和部署验收由主集成负责，不能由本专项通过推断全部已上线。

## 备份、发布和回退

主13文件基线由主集成先行保存。追加wiki_store/graph_store/wiki_synthesis均在编辑前复制到`.dev-run/profile-context-20261022/baseline/src/user_profile/`，哈希保存`baseline-extra-facts.json`。不覆盖已有未提交内容，不用git reset。

本协作任务**未部署、未改生产画像/会话/DB、未改总索引**。回退仅恢复明确代码文件与manifest，由主任务按联合发布记录执行，保留新保存的用户资料。后续由主任务统一更新PROJECT_MEMORY与总操作日志。
