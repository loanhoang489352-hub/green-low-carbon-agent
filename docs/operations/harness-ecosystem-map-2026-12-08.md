# 当前 Agent Harness 生态图（代码核对）

日期：2026-12-08。此图是只读架构盘点，没有修改服务行为、业务数据或重新发布。依据为当前工作区 `src/server/app.py`、`src/server/stream_runs.py`、`src/agent/core.py`、`src/agent/run_context.py`、`src/agent/domain_execution.py`、`src/agent/tool_dispatcher.py`、`src/agent/tool_runtime.py`、`src/agent/travel/plan_check.py`、`src/agent/energy/handler.py`、`src/skill_market/{quality,installer,loader}.py`、`src/plugin_system/loader.py`、`src/agent/experience.py` 和 `src/observability/agent_caretaker.py`。较旧的 `AGENTS.md` 目录树与实际代码有差异，以源码为准。

```mermaid
flowchart TB
  UI[Web / 手机端] --> API[HTTP 网关：鉴权、限流、审计]
  API --> CORE[GreenAgent：需求理解与领域路由]
  API --> STREAM[部分请求：流式 Run 与事件]
  STREAM --> CORE
  CORE --> CTX[上下文：近期对话、记忆、画像、Wiki/RAG、经验召回]
  CORE --> RUN[RunContext：用户/会话归属、时间及调用预算、取消检查、步骤日志]
  RUN --> DOMAIN[领域执行合同：prepare → propose → execute → validate → revise≤1 → finalize]
  RUN --> REACT[通用 ReAct：目前仅 advise/greet]
  DOMAIN --> TRAVEL[出行：站点/路线/碳排证据及 plan_check]
  DOMAIN --> ENERGY[家庭节能：来源约束、估算与行动校验]
  REACT --> DISPATCH[工具分发：权限、参数 Schema、能力预算]
  TRAVEL --> ADAPTER[地图/天气等外部适配器]
  DISPATCH --> REG[Tool Registry / 有界线程运行时]
  REG --> ADAPTER
  MARKET[技能市场：准入、摘要、安装/加载复核] --> REG
  PLUGINS[插件：防覆盖、鉴权路由、路径限制] --> REG
  TRAVEL --> RESULT[结构化结果/报告投影]
  ENERGY --> RESULT
  REACT --> RESULT
  RESULT --> API
  API --> UI
  RUN --> OBS[Trace、Run Journal、流式事件]
  OBS --> CARE[问题管家：结构化巡检]
  CARE --> RSI[经验候选 → 留出与旧成功回归 → 激活/撤回]
  RSI -.受控召回.-> CTX
```

## 关键边界

- `RunContext` 提供请求范围的协作式截止、次数预算和身份绑定，不是数据库事务或强制进程隔离；工具等待超时后底层线程可能仍在执行。
- 领域合同已具备统一六阶段，但并非所有 Agent 路径都由同一合同驱动。生产 `USE_REACT=true` 只使 `advise/greet` 进入通用 ReAct；出行、家庭节能先进入专用流程。独立 ReAct API 的协议门禁仍未开放。
- 出行有推荐结果 `plan_check`，家庭节能有来源/数值守卫；结构化校验不能证明外部事实绝对正确。
- 技能市场安装与加载前有整包摘要/权限校验，产品仅放行已策展技能；获准 Python 入口仍在主进程，没有 OS 沙箱或代码签名。
- `ExperienceStore` 的经验激活要求独立留出和旧成功回归；生产召回受开关限制。管家负责观察与提出问题，不自行执行未经验证的修复。用户已要求暂停本聊天的“绿色智能体问题管家”定时任务，自动任务状态经本地配置核对为 `PAUSED`；服务内置每 10 分钟结构化扫描不属于这次定时任务暂停范围。

本次验证为源码只读核查及定时任务状态读取；未运行端到端架构测试，图中箭头表示代码调用或依赖关系，非所有请求都必经的唯一链路。下一步若要提升执行栅栏，应先为插件/工具建立低权限进程隔离，再统一领域与通用 ReAct 的执行合同及独立回归评测。
