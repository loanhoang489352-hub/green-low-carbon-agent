# Green Agent 深度代码审计与论文创新对齐升级规划记录

日期：2026-12-17  
状态：**已完成只读探查与总体设计归档，待用户审批决策项 D1–D5 后启动实现**（未改业务源码、配置、数据库或线上发布）。

## 1. 本轮实际执行（全只读）

1. **项目记忆与论文材料核查**：
   - 核读 `docs/PROJECT_MEMORY.md`、`docs/operations/green-lean-20261216.md`、`docs/design/green-lean-20261216.md`。
   - 核读 118 页修订稿对照（`output/thesis-dynamic-20261213/答辩与修改对照.md`）、十项优先评审意见（`docs/operations/thesis-review-20261214.md`、`docs/research/thesis-review-20261214/审阅稿.html`）、完整修订方案（`docs/design/thesis-revision-plan-20261213.md`）与本地 22 份参考硕士论文对照精读（`docs/research/thesis-comparison-20261213/reading.md`、`论文参考集合/`）。
2. **全代码库深度只读审计**（主审 + 两路并行只读研究子代理）：
   - **核心架构线**：核查 `src/main.py`、`src/server/app.py`、`src/agent/core.py`（3,979 行）、`turn_runtime.py`、`loop/{loop,deciders,harness,actions}.py`、`domain_execution.py`、`tool_dispatcher.py`、`reflector.py`、`context_pack.py`、`context_builder.py`、`experience.py`、`memory/{short_term,working,structured,session_state,consolidation,memory_agent}.py`、`travel/evidence_subagents.py`、`knowledge/neo4j_projection.py`。
   - **个性化与知行鸿沟线**：核查 `src/user_profile/{user_profile,conversation_facts,domain_mining,dynamic_updater,personalized_recommender,theory_profile,behavior_store,profile_graph,wiki_edits}.py`、`src/agent/behavior.py`、`src/agent/energy/{handler,planner,constraint_application,personalization,weekly,tracker,jev_ranker,task_state}.py`、`src/agent/travel/{handler,route_handler,strategies,styles,objectives}.py`、`src/agent/tools/extended.py`、`src/llm/client.py`、`src/scheduler.py`、`config/{theory_profile,behavior_support}.json`。
   - 核查 `git status --short` 与 `green-lean-20261216` 本地候选状态。
3. **设计文档产出**：
   - 新建总体设计方案 [thesis-antigravity-upgrade-20261217.md](../design/thesis-antigravity-upgrade-20261217.md)，提出四大升级支柱与 5 项待审批决策表（D1–D5）。

## 2. 关键实证发现摘要

- **架构层面**：四套执行循环割裂（`CentralLoop` / `run_domain` / `run_react_loop` / 单次 LLM 聊天）；工具串行执行且全量注入 Prompt；`EnergyHandler.revise()` 为 `NotImplementedError`、`Reflector` 不能补调工具；`SessionStateStore`/`ExperienceStore` 未接入普通聊天，`MemoryConsolidator` 仅普通聊天触发；确认存在多处 0 调用死模块（`src/agent/planner/`、`memory_agent.cascaded_recall`、`rag/graphrag.py`、5 个画像/推荐方法）。
- **个性化与论文层面**：`EnergyPlanner` 除 `money` 外所有优先级均按 `(difficulty, id)` 同序，`comfort` 暴力硬删 4 项行动；出行打分使用硬编码全局权重 `{0.4, 0.2, 0.2, 0.2}` 且无个人约束；`personalized_recommender.py` 存在死函数且五阶段塌缩为三档、`get_suggestion_strategy()` 在 LLM 路径被丢弃；`BehaviorStore` 与 `theory_profile` 分别锁死在 `shadow` 和 `ranking: unchanged`；`WeeklyEnergy` 仅 `unsupported`/`already` 回流筛选，`comfort`/`family`/`forgot` 无闭环重排，且系统无主动复盘/弹性失误恢复机制。
- **发布基线**：生产仍运行 `20261213-104055-8aed00`，`green-lean-20261216` 候选未上线，监督器已用 `2/3` 次加载预算。

## 3. 测试、部署与限制

- **测试命令与结果**：本轮为纯只读审计与设计，未修改代码，未运行新增测试（既有 `green-lean-20261216` 隔离测试基线为 667 通过 / 3 跳过 / 0 失败）。
- **部署状态**：无变更，生产服务与 `data-prod` 未触动。
- **限制**：本轮未修改任何业务代码、未调用外部模型、未读取生产用户隐私对话。

## 4. 未完成项与下一步

- 等待用户对设计文档第 5 节的 **D1–D5** 逐项批复（同意／拒绝／修改）。
- 获批后按批复范围分期实现、建立论文级自动消融评测套件、在隔离环境逐期回归验证，并在监督器预算维护后按受管发布流程上线核验。
