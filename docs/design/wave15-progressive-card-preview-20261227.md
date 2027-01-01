# Wave 15 设计方案：渐进式 `card_preview` 提前出卡与乐观打卡反馈（2026-12-27）

## 1. 目标与依据

落实前沿 Agent UX 方法论调研报告（`docs/research/agent-ux-methodology-survey-20261227.md`）中的 **#2（Google A2UI / Vercel AI SDK 受控组件流与乐观更新）**，消除两个高感知延迟点：

1. **家庭节能首屏等待（2–4 秒黑盒等待 LLM 解释）**：`EnergyPlanner.generate_plan()` 实际仅需 ~40ms 即可完成设备校验、约束过滤与 Top-3 行动排序，但此前用户必须等待 `reasoner.explain()`（LLM 生成 2–4 秒）全部结束后才看到方案卡片。
2. **行为打卡反馈迟滞**：登录用户点击「✓ 今日做到 / ◐ 做到一半 / ✕ 今天没做到 / ○ 今日无机会」时，需等待 `/api/behavior/quick-checkin` 网络往返才能看到 Beta-Bernoulli 能力阶梯进度条变化。

## 2. 改动范围（共 4 个受管生产文件）

1. `src/agent/energy/handler.py`
   - 在 `work.trace.finish(work.energy_step, ...)` 的 `detail` 中追加结构化 `card_preview` 字段（仅含已通过守卫的 Top-3 行动标题、难度、执行时机、`focus`、`plan_stage` 与严格受 `estimate_kind` 门控的估算摘要；缺量化依据时不输出虚假数值）。
   - 复用现有 `stream_runs.py` 的 `on_step → EVENT_STATUS(detail)` 通道，零新增 API、零额外 LLM token、同时兼容 Durable Runs / SSE / Polling 三种传输。
2. `web/index.html`
   - 在 `appendLiveTrace(entry)` 中监听 `entry?.detail?.card_preview`，当 `streamBubble` 仍处于流式等待态时，立即将 `.ga-stream-skeleton` 原地水合为 `.ga-card-preview` 渐进预览卡（展示已核验 Top-3 行动 + `正在生成个性化说明…` 实时状态条），终态回答到达后无缝替换为完整卡片。
   - 在 `window.FrontierUX` 暴露纯函数 `renderCardPreview(bubble, preview)` 以便单测与复用。
3. `web/codex-ui.css`
   - 为 `.ga-card-preview`、`.ga-card-preview-head`、`.ga-card-preview-list`、`.ga-card-preview-foot` 与乐观打卡态 `.thx-btn.is-optimistic` 添加轻量样式（遵循 WCAG AA 对比度与 `prefers-reduced-motion`）。
4. `web/theory-showcase.js`
   - 将登录态 `/api/behavior/quick-checkin` 升级为 **乐观更新 + 权威对账 + 失败精确回滚**：
     - 点击瞬间（`<16ms`）快照当前 `lastLadderState` 与 `(localAlpha, localBeta, localSucc, localFail)`，立刻用同一 Beta-Bernoulli 公式渲染预览阶梯并提示 `✓ 已记录（正在云端同步…）`。
     - 服务端返回 200 后用权威 `j.adaptive_difficulty` 对账并更新 `localAlpha/localBeta/localSucc/localFail`；若网络或服务端报错，则精确恢复快照并提示 `同步失败，已恢复原状态，请稍后重试。`（绝不虚报已落盘）。

## 3. 安全与不变量守卫

- **零伪造碳排**：`card_preview` 仅在 `estimate_kind == "quantified"` 或存在 `quantified_fields` 时展示数值，否则仅显示行动标题与定性标签。
- **零假落盘**：乐观打卡必须明确标注「正在云端同步…」，并在异常时完整回滚 DOM 与后验计数。
- **向后兼容**：不改变 `stream_runs.py` 事件协议，不改动 Jev 配置、检索权重或论文文件。

## 4. 验证与回退

- **自动化验证**：
  - 新增 `tests/test_wave15_progressive_preview_20261227.py`（覆盖后端 `card_preview` 产出与定性/量化诚实门禁、前端 `renderCardPreview` 原地水合、乐观打卡成功对账与失败回滚）。
  - 回归 4 套 Playwright UI 套件（`staged_ux_studio_ui_20261218.cjs`、`codex_stream_ui_20261217.cjs`、`month_ui_20261219.cjs`、`travel_map_ui.cjs`）+ 家庭节能相关 Python 回归测试。
- **线上核验**：受管发布并核验本地 `127.0.0.1:8001` 与公网 `https://greenagent.top` 20/20 探针、`restarts={server:0,tunnel:0}`。
- **回退方案**：保留 Wave 14（`20261227-032412-472a3e`）完整镜像与 25 库热备，支持一键切回。
