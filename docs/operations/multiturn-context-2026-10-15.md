# 多轮上下文与缓存子任务实施记录

日期：2026-10-15。状态：已实现并通过针对性隔离测试；主任务仍在集成，未由本子任务部署。设计依据为 `docs/design/multiturn-conversation-repair-2026-10-15.md` §§5–10、`multiturn-code-audit-2026-10-15.md` 和 `wiki-profile-concurrency-2026-10-15.md`。

## 实际改动

- `src/agent/context_compactor.py`：提供 normalize_history/prepare_history/history_metrics。最近3轮按完整轮次保留；默认历史预算1600估算token；优先保住用户头尾约束，缩短助手冗长正文；旧用户约束以有来源的提取式资料封装，明确不能覆盖当前请求/确认画像。压缩后的历史再次准备保持幂等；只去除最后一条与当前消息完全相同的pending user。
- `src/agent/core.py`：本子任务仅修改末尾 `_recent_conversation_history/_compact_history`，移除1500字预截断并委托统一契约。主任务对该文件其他位置的修改单独集成。
- `src/llm/client.py` 和 `src/llm/__init__.py`：仅历史准备循环改成统一函数，移除二次500字截断与摘要角色重写；Wiki逻辑保留。
- `src/agent/cache/query_cache.py`：v3完整内容SHA256键，取消200字截断；数值文本保留小数点、正负号等标点；完整上下文、当前语义画像、任务状态、模型版本、Wiki和资料分别参与指纹。model_cache_identity只读provider/model/updated_at，不读取或解密密钥。
- `src/agent/graph/nodes.py`：历史去掉pending当前user，缓存包含历史/模型/工作记忆等；action_reports改成最新画像事务内增量追加，不把旧eco块整体写回，保留并发确认事实及行动。
- `tests/test_wiki_retrieval_store_integration.py`：修正一次测试误报。原断言禁止完整上下文出现“99”，但合法SHA哈希也可能含此字符；改为检查具体shower_flow_lpm字段，不降低实际账户隔离断言。

## 合成基线及回归

修改前纯函数复现：完整问题前缀相同但尾部预算1.5/15的缓存key碰撞；270字用户约束加1500字助手回答只保留assistant；2000字单user在100预算下仍超预算。无真实用户输入、无网络调用。

针对性命令（DATA_DIR独立设为 `.dev-run/multiturn-focused-testdata`）：

```text
.venv/Scripts/python.exe -m pytest tests/test_multiturn_context_contract.py tests/test_context_compactor.py tests/test_p6c_query_cache.py tests/test_wiki_retrieval_store_integration.py tests/test_conv_history_cancel_stream.py::TestHistoryInjection -q --basetemp .dev-run/pytest-multiturn-focused
```

结果：**40 passed**。包含新13项回归：用户末尾约束经过最终两个prompt入口仍存在；长助手不挤掉用户；摘要角色与提取式来源保持；准备幂等；pending当前user仅删除一次；LangChain形式消息归一化；不同小数/正负/比例/百分比不共用缓存；长query/历史/模型/任务/Wiki变化自动miss；只读模型版本；intake_paused；事件屏障下两个管理器交错修改仍保留新确认兴趣、并发行动与本次行动。

额外40种合成长短消息组合的纯函数检查：超预算样例0，非幂等样例0。此检查是有限构造样例，不代表所有输入的形式化证明。

## 较宽回归中发现的集成问题

一次49项旧core/trace+新契约组合得41 passed、8 failed，已通知主任务：

- 并行主core修改中的ReAct路径使用未定义intent_result（及随后SSE失败）；非本子任务所有位置。
- 旧cache测试仍要求query字串拼接“对话上下文”，需改成实际新_context_fingerprint断言。
- 旧energy/legacy测试预期与当前自动补数开关及文案不符；需逐项判定，未把它们标记通过。
- 旧取消测试要求物理工作尚未退出就立即启动第二任务，与已有有界并发设计冲突；本子任务没有绕过容量保护。

以上属于当时的中间集成结果；主任务后续修复/验证应另记，不能将40项针对性通过说成全仓全部通过。

## 交付与边界

主任务可在trace中使用 `history_metrics(prepared,original)` 记录消息数、估算token、预算、摘要/摘录数和折叠数，不记录私密正文。缓存接入使用 build_cache_profile 与 model_cache_identity，主core其他接入由主任务完成。

局限：token估算不是模型精确tokenizer；历史1600是局部预算而非最终整包精确窗预算；旧内容采用提取式摘录，不宣称LLM语义总结；自然语言关键事实仍可能超出有限摘录覆盖，需更大匿名黄金集评估。所有原始STM消息保持，未删除或修补生产历史。

本子任务没有发布文件、重启服务、修改生产配置或真实用户画像。回退仅恢复相关代码与缓存key版本；不回滚数据库事实，不删除人工Markdown或确认更正。主任务负责明确文件发布、固定公网验证和总实施记录。

## 发布前审查追加：槽位污染与历史system边界

主任务在发布前追加只读复查。纯合成反例确认：当前等待花洒流量时，“我想问第2项有没有风险”会被宽松数字解析识别为2升；“我家4个人”会识别为4升。均未对生产画像调用。另发现未知来源的system历史在没有旧用户摘录时可被原样重放；这不是一个新发现的公网角色写入接口，但违反统一历史资料边界。先在正式方案§7记录具体修法后，主任务明确授权收口。

实际追加：

- `energy/intake.py` 提供 strict_intake_answer、intake_reply_control、is_intake_question，保留旧parse_field_answer兼容接口。仅接受本字段合法裸值/单位或本字段明确片段；问句、编号条目、假设和其他字段数字不能确认当前槽位。多字段句分别定位字段，不抓整句第一个数字。
- core只修改 `_handle_energy_intake_answer` 的当前字段/控制与值解析；routing只修改对应问卷guard。其他字段已由事实入口保存时，可保留当前问题，但不推进或污染它。
- 报告短答共用strict/control边界，并允许可选answer-only hints；core只从 report_reply.answer 提取设备，问题示例不参与。普通“不知道/我不知道”仍记当前字段unknown，“不知道第2项有没有风险”不会。
- 历史system只有固定前缀、固定资料声明且JSON schema合法的提取式摘要可保持幂等；未知system一律JSON引号封装于资料边界，禁止原样重放。此工程边界不宣称自然语言提示注入已经被形式化解决。

最终针对组（独立DATA_DIR `.dev-run/multiturn-strict-testdata`）：

```text
.venv/Scripts/python.exe -m pytest tests/test_multiturn_context_contract.py tests/test_multiturn_task_repair.py tests/test_energy_intake.py tests/test_energy_intake_persistence.py tests/test_context_compactor.py -q --basetemp .dev-run/pytest-multiturn-strict-final
```

结果：**70 passed**，其中契约22、任务16、原intake16、持久化8、压缩器8。与此前40项有重叠，不能相加为唯一测试数。新增覆盖错误槽位、编号问题、正常8升、未知、显式多字段flow、报告设备只读回答、未知system包装及预算。运行代码已通知主任务冻结；发布及最终联合回归由主任务继续。
