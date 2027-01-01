# REA/Codex 对照后的执行过程体验改进记录

日期：2026-12-06。设计先行：[设计与架构核对](../design/codex-rea-agent-experience-2026-12-06.md)。证据来源：同文所列 REA 原仓库、OpenAI Codex 公开协议、本项目源码与隔离浏览器回归；未安装或运行 REA，未分析私有二进制。该对照不等同于复刻 Codex。

## 实际改动

- `web/index.html`：实时轨迹默认折叠；摘要从已到达的真实 trace 计算当前阶段、步数和终态。稳定 step id 更新同一行，新事件不重置用户展开状态。最终把原面板移入本轮回答；等待补充、部分完成和错误分别标明。
- `tests/chat_trace_ui_regression.cjs`：校验状态更新、去重、摘要、异常状态、转义与耗时。
- `tests/stream_progress_ui_20261115.cjs`：以合成 Run 模拟 trace 与正文增量、重复事件、最终归属、手动展开保持及 390px 视口。
- `scripts/publish_codex_trace_ui.py`：只发布 `web/index.html`；复用既有受管流程及动态全库在线备份。未变更后端事件、地图、路线决策、画像、记忆或 RSI 规则。

## 验证

| 检查 | 实际命令与结果 |
|---|---|
| 轨迹单测 | `node tests/chat_trace_ui_regression.cjs` 通过；同 id 保持一行，错误/待补充/部分完成均有明确文案。 |
| 全页流式回归 | `NODE_PATH=... node tests/stream_progress_ui_20261115.cjs`，工作区和冻结候选各通过一次；首段正文在完成前可见，完成正文无重复，1 次 Run POST，0 浏览器异常，trace 与最终回答关联，窄屏可见。测试使用合成 Run，真实模型请求为 0。截图：`.dev-run/sdk-theory-skills-stream-20261115/stream-before-finish.png`、`stream-mobile-final.png`。 |
| 发布候选 | `python scripts/publish_codex_trace_ui.py build`：旧/新均 846 文件，845 非目标文件不变；`preflight` 通过，旧受管 Run `cb179f3c2cf04243a16c436cd7893c81`。 |
| 发布 | `python scripts/publish_codex_trace_ui.py apply`：`published`，新 Run `7d607c9a4dcb42f09dbcfadce168037c`；18 个生产 SQLite 数据库在线备份，实际回退 0。回执 `.dev-run/codex-trace-ui-20261206/publication.json`。 |
| 公网 | `https://greenagent.top/api/ready`、`/api/health`、`/` 各返回 200；公网首页含 `traceHeadline` 与最终归属逻辑。去掉换行差异后，发布页面主体与公网内容逐字一致；Cloudflare 在关闭 body 前注入 367 字节统计脚本，因此整个响应原始 SHA 不同。受管服务运行中、local ready 为真、server/tunnel 重启计数均 0。 |

## 状态、限制与下一步

已实现、已在隔离浏览器验证、已发布的是**执行轨迹呈现**。当前架构已具备持久 Run、seq 去重与流式正文；本轮没有新建通用规划/执行核心。没有用真实用户任务测量理解度、任务完成率或 P95 改善，不能声称与 Codex/Claude Code 能力等同，也不能称 Agent/Skill RSI 完全自动。下一步按设计文档固定跨领域任务集和指标，先对出行接入可复放的任务决策合同，再评估上下文证据适用性与经验候选泛化。若本次 UI 回归异常，`python scripts/publish_codex_trace_ui.py rollback` 在现有受管 Run/无活跃任务条件下按备份恢复单页和清单，再核验公开 ready/health；生产数据库备份保留供审计，本轮未用其恢复。
