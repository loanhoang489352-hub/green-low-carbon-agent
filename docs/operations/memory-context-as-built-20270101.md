# 记忆与上下文实现核查记录

2027-01-01 · [完整说明与流程图](../design/memory-context-as-built-20270101.md)

本次为现状解释与只读核验，交付文档和索引。未改产品代码、生产数据、模型、参数或接入配置，未发布新版本。工作区已有其他改动，核查对象为状态显示 running 的 `20261231-022242-79ce66`。以下定位以该版本为准。

## 实现入口

| 查什么 | 文件与行号 |
|---|---|
| 处理一轮、归档、更新画像 | [core.py](../../src/agent/core.py) 825–831、944–982、1183–1354 |
| 短期与长期衔接 | [turn_memory.py](../../src/agent/turn_memory.py) 78–94、138–149，[consolidation.py](../../src/memory/consolidation.py) 154–185、231–267 |
| 会话原文与状态摘要 | [short_term.py](../../src/memory/short_term.py) 45–52、478–503、624–665，[session_state.py](../../src/memory/session_state.py) 43–94、95–158 |
| 当前任务、并发写入与恢复 | [demand.py](../../src/agent/routing/demand.py) 52–134，[task_stack.py](../../src/agent/routing/task_stack.py) 137–209，[task_context.py](../../src/agent/routing/task_context.py) 195–303 |
| 路由与行程 | [jev.py](../../src/agent/routing/jev.py) 145–156，[出行状态](../../src/agent/travel/state.py) 353–362，[行程处理](../../src/agent/travel/handler.py) 379–495、559–600、949，[单站确认](../../src/agent/travel/selection.py) 22–46 |
| 画像与用户 Wiki | [domains.py](../../src/user_profile/domains.py) 122 起，[wiki_retrieval.py](../../src/user_profile/wiki_retrieval.py) 108–254 |
| 历史压缩、预算、资料包 | [context_compactor.py](../../src/agent/context_compactor.py) 17–41、266–396，[context_budget.py](../../src/agent/context_budget.py) 65–100，[context_pack.py](../../src/agent/context_pack.py) 17–48、273–386 |
| 最终消息拼装 | [client.py](../../src/llm/client.py) 2190–2318，[core.py](../../src/agent/core.py) 2611–2617、4497–4553、4559–4628，[家庭节能](../../src/agent/energy/handler.py) 416–446 |
| 认知记忆与召回 | [codex_memory.py](../../src/memory/codex_memory.py) 242–410、512–618，[cognitive_memory.py](../../src/memory/cognitive_memory.py) 341–460、486–606，[structured.py](../../src/memory/structured.py) 54–139，[recall_ranking.py](../../src/agent/recall_ranking.py) 56–77 |
| 工具、程序经验与定时器 | [tool_dispatcher.py](../../src/agent/tool_dispatcher.py) 727–744，[experience.py](../../src/agent/experience.py) 222–346，[scheduler.py](../../src/scheduler.py) 299–339 |

## 只读生产核查

用 PowerShell `Get-Content .public-run/state.json -Raw | ConvertFrom-Json | Select-Object status,release_id,updated_at` 获取指针。使用 `sqlite3.connect("file:data-prod/<库名>.db?mode=ro", uri=True)`，以 COUNT、状态分组及数值型预算字段核对。以下为全库瞬时行数，不代表单个用户，不相加计算记忆条数。

| 项目 | 观测 |
|---|---|
| 对话与任务 | 186 条 conversations，最长一条元数据计数为 58 条消息。201 条 dialogue_state，40 条 session_state。不同用途、写入条件和保留期决定了数量可以不同 |
| 个人资料 | 444 条字段证据，391 个画像节点，349 条画像边，609 页个人 Wiki |
| 跨会话 | 53 条活跃结构化语义记录。25 条情景记录中 8 条状态 active，13 条已替代，4 条已删除。14 条会话纪要中 9 条标为 llm_extract，5 条标为 deterministic |
| 经验与反思 | procedural_routines 和 agent_experience.lessons 均 0 条，改进收件箱 7 条，独立 reflexion_lessons 8 条。固定技能另计。启用经验需要独立验证与回归，不能据收件箱推断已自动学习 |
| 旧数据 | user_memories 共 8,133 行，最近写入日期 2026-12-12。该数量不能当作新检索器可用事实数 |

在[上次核查](task-context-profile-audit-20270101.md)定位的会话里，只复核第 5、6、8、9 轮 memory 步骤的数字字段。依次读入 8、10、14、16 条历史消息，约 319、397、538、619 个 token。四轮历史配额都是 4,800，摘要和截断计数均为 0。只能排除共享历史准备阶段的压缩，不代表每个后续路由和模型都看到了全部内容。

## 离线检查

使用项目虚拟环境的 Python 3.14.3，`-B -X utf8`。在 .dev-run 新建隔离目录，DATA_DIR、ENV_FILE、KNOWLEDGE_BASE_DIR 指向隔离位置，LLM_MOCK=1，移除外部凭据环境，禁止 Python socket 连接与解析。将受管发布版 src 加入模块路径。仅复制以下测试及 conftest 到隔离 tests 目录，校验 agent 模块从 release 加载。

```text
pytest.main(["tests", "--basetemp=<隔离目录>/tmp", "-q", "-p", "no:cacheprovider", "--tb=short", "--disable-warnings"])
test_context_budget_opt1220                     8
test_codex_memory_task_stack_20261219         13
test_context_compactor                         8
test_context_pack_logic_20261023              19
test_recall_ranking_opt1221                    5
test_session_state_opt1221                     3
test_session_state_20261212                    3
```

共 59 项通过。以下为额外的合成观察，不计入通过数。

- `prepare_history(history, keep_turns=6, budget_tokens=4800, query=...)` 运行 3 组。首轮含合成起点纠正，后续为重复问答，查询起点。4 个短轮保留 4 对，无摘要，估算 109 token。24 个短轮保留 16 对加 1 摘要，约 666 token。24 个长轮保留 6 对加 1 摘要，7 条被截短，约 4,800 token。三组均保留首轮的合成起点。
- 从临时主画像写入家庭人数、面积和通勤方式。用 `build_context_pack` 对比 `profile_memory_context(profile)` 与显式传入 travel。前者在出行任务中包含三个字段，后者只含通勤。说明筛选能力已有，尚未在所有入口使用。
- 用 2 个已确认地点、1 个无候选地点构造虚拟行程。通过 `task_prompt_message` 和 `llm.build_chat_prompt` 组装，故意不传聊天历史，隔离任务投影本身。无更新、一次明确改名、改名后追加 25 条长更新三个条件下，都能看到待选序号；只有第二种看得到目标全名。三种都未独立给出前站名称和 unmatched。家庭人数、面积、通勤三个字段均出现。此为本地调用前的消息构造实验，未获取也未向外发送真实模型请求。

未做线上写入、供应商分词复核、逐次定时器审计和全库删除测试。后续可按决策点跟踪哪些字段被传入、哪些被裁减和是否改变执行结果。仅在用户要求修改产品时实施。
