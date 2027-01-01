# ai-agent-book 对照当前 Agent 架构：只读核查

日期：2026-12-06。问题：是否实际使用 `bojieli/ai-agent-book` 优化架构，是否达到一流 Agent。先读 `docs/PROJECT_MEMORY.md` 和此前[设计/审查](../design/travel-map-personal-advice-agent-audit-2026-12-06.md)、[实施记录](travel-map-personal-advice-agent-audit-2026-12-06.md)，再只读核查隔离克隆、当前源码和评测资料。该书是参考资料，不能当作认证标准。

## 证据与判断

- 参考仓库在 `.dev-run/reference/ai-agent-book`，`git rev-parse HEAD` 为 `2290708c011a17436af18dd67487747952c240f7`。既有记录证实 2026-12-06 阅读 `book/chapter2/3/5/7/9.md`，针对上下文、记忆、Coding Agent、评估和持续进化做过限定对照，未执行第三方代码。来源：[原仓库](https://github.com/bojieli/ai-agent-book)，本次复核日期 2026-12-06。
- 参考后的实际修复是地图历史隐私投影说明及重新规划入口、实时路线大数据 DOM 持有方式、按已核验路线和明确画像/天气生成有限建议；随后另一个任务基于公开 Codex 协议改进执行轨迹 UI。均已按各自发布记录上线。不能把这些局部修复叙述为“按书全面重构 Agent”。
- 当前 `src/agent/travel/route_handler.py` 有出行五阶段计划、真实工具调用、`plan_check` 候选校验、失败分支和交付证据。`src/agent/planner/` 的 `TaskDecomposer/Planner` 仍未由 `src/agent/core.py` 主路径直接调用；出行之外没有一个已验证的领域无关 plan-and-execute 合同。
- `src/agent/context_pack.py`、`context_compactor.py`、记忆与画像已有分层装配；既有只读[核查](memory-context-explanation-2026-11-29.md)指出全 Prompt 精确预算、摘要角色一致性、整合去重和跨任务适用证据等缺口。本轮没有重新运行记忆性能试验。
- `src/server/stream_runs.py` 的持久 Run、seq 和 `src/agent/trace.py` 的执行事件可支持续接与审计。`src/agent/experience.py` 有纠正/Run/失败测试关联、独立 3+3 验证、激活与撤回；需域开关，自动生成跨任务新规则和真实泛化收益未验证。
- `tests/eval/agent_stage_cases_v1.json` 有 8 个基础合同案例，元数据明确 `developer_synthetic_contract_not_independent_review`。另有 RAG/技能/节能用例和大量单元与浏览器回归。尚无可核查的跨领域独立任务集、同任务多次运行 Pass^k、端到端正确率/恢复/成本基线与对照实验；不能据测试数量推断一流水平。

本次判定：**确实参考过该书并由此形成了局部设计/实现；未完成其所述完整架构实践，也没有证据证明达到 Codex/Claude Code 或任何统一的“一流 Agent”门槛。** 对绿色低碳领域，它有较完整的原型组件和可发布的专项能力；对通用 Agent，核心规划、全域证据合同和独立可靠性评估仍是缺口。

## 方法、限制与下一步

本轮命令为 `Get-Content`、`rg`、`rg --files`、`git rev-parse HEAD` 和读取测试集元数据。无产品源码/配置/数据库改动，无测试执行、真实模型或地图调用，部署状态不变，回退不适用。没有编造成功率。建议先冻结覆盖出行、节能、知识问答、插话/更正、工具失败/恢复的独立任务集，按最终环境状态和轨迹首错判定；同题重复运行并报告 Pass^k、P95、工具成本和隐私/权限违例。再以出行为首个纵切片实现共享任务决策合同，验证对现有成功场景无退化后扩展到其它领域。
