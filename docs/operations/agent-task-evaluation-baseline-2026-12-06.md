# Agent 跨领域开发回归基线实施记录

日期：2026-12-06。依据[设计](../design/agent-task-evaluation-gate-2026-12-06.md)实施。前端改版先完成并上线，随后只读核查 `domain_execution`、出行路线核验、节能增强入口、知识证据、上下文与经验门禁。

## 实际改动

- `tests/eval/agent_task_regression_v1.json`：冻结 6 个已知开发回归节点，覆盖出行聊天重试、雨天骑行排除、节能共享执行相位、知识证据日期、跨域上下文和经验激活撤回。每例注明领域、层级与断言重点；清单显式标为 `developer_regression_not_independent_holdout`。
- `scripts/eval_agent_tasks.py`：逐例逐轮独立进程和数据目录，严格校验节点路径及重复，保存 JUnit/日志/manifest 与源码 SHA；任一轮失败即整体失败。报告 Pass^k 与 P95/中位**测试进程**时延，外部工具成本、用户可见时延与首错阶段均标“未测量/未埋点”。没有新增模型参数更新、线上经验召回或生产数据读取。
- `tests/test_eval_agent_tasks_runner.py`：不存在的测试节点必须失败、留下日志，不能记成通过。

## 验证

| 命令 | 实际结果 |
|---|---|
| `python -c ... ast.parse(...)`、`load_manifest`、`git diff --check` | 语法/6 例清单/补丁格式通过。 |
| `python scripts/eval_agent_tasks.py --repeat 1` | 首轮隔离兼容检查：6/6 通过，报告 `.dev-run/agent-task-eval-20261206T022306Z-de453f/report.json`。 |
| `python scripts/eval_agent_tasks.py --repeat 3` | 最终冻结 runner 版本：18/18 次通过、6/6 题 Pass³，P95 测试进程 3893ms、中位 2316ms。报告 `.dev-run/agent-task-eval-20261206T022639Z-70d8c9/report.json`，各轮 JUnit 与日志同目录。第一次三轮试跑报告另存 `.dev-run/agent-task-eval-20261206T022339Z-3a1602/report.json`，其后补充 runner 自身 SHA 和重复节点拒绝再重跑。 |
| `python -m pytest tests/test_eval_agent_tasks_runner.py -q` | 1 passed；不存在节点返回非零并归档，Pass¹ 为 0。 |

## 状态、限制与下一步

这是已实现、已在隔离环境验证的**开发评测基础设施**，没有发布到生产，也没有改变线上 Agent 行为；回退为撤回脚本与清单，线上回退不适用。六例来自已见旧测试，不能称独立留出或自然人任务；18/18 不能外推成真实 Agent 成功率。当前没有足量跨网络 Run、模型成本、最终行为采纳或首错阶段数据。下一步由未参与优化的来源提供独立任务与真值，增加最终状态/轨迹评分，再针对共同 TaskDecision、证据适用日期/撤回与硬约束做反事实，沿用本清单防旧场景退化；没有独立验证前保持 Agent 经验域召回默认关闭。
