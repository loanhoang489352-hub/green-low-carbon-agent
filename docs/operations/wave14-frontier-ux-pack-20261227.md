# Wave 14 实施与线上验证记录：Frontier UX Pack（2026-12-27）

- **任务对应设计文档**：`docs/design/wave14-frontier-ux-pack-20261227.md`
- **调研来源**：`docs/research/agent-ux-methodology-survey-20261227.md`（Top 6 借鉴项之 #3 Perplexity 内联引文悬浮卡、#4 Magentic-UI 共规划可编辑条件芯片、#5 运行中预输引导提示、#6 CHI 2026 绿色省算透明徽章）
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并线上验证通过**
- **线上 Release ID**：`20261227-032412-472a3e`
- **Manifest SHA-256**：`4c62b3b88df5745662b85be6e275599d906ef5ca5c95cbd876bc33ed491e445e`
- **首页 SHA-256（127.0.0.1:8001 与 greenagent.top 一致）**：`4ac0b96ab2f6c01b4768f2a03eab8929f17927a2f74fa4bc4018fa333dd9aa18`
- **前序回退基线**：`20261227-031753-3cbe5a`（Wave 13，25 个快照已备份）

## 1. 实际改动文件（共 2 个生产前端目标文件）

1. `web/index.html`
   - 新增 `window.FrontierUX` 模块：
     - `mountInlineCitations(messageDiv, refs)`：基于结构化 `knowledge_refs` 渲染 Perplexity 风格 `[1]` `[2]` 可交互引文胶囊与悬浮/聚焦 Popover 证据卡（展示标题、来源、生效状态标签，零额外接口请求）。
     - `mountCoPlanningChips(cardEl, kind, payload)`：在家庭节能卡与低碳出行卡顶部挂载 Magentic-UI 风格可编辑约束条件胶囊（如 `❄️ 严寒禁骑守卫已生效`、城市/气候区、偏好标签），点击即可一键回填或修改条件重算。
     - `mountEcoComputeBadge(messageDiv, meta)`：在命中缓存/规则快轨/零额外 LLM 推理的回复底部显示 CHI 2026 绿色省算透明徽章（`🌱 绿色省算`），仅在存在真实后端信号时呈现，绝不编造节碳数值。
   - 在流式运行态输入框挂载轻量级预输引导提示（`运行中可预输补充约束`），保持原有 `sendMessage` / `queuePendingInput` 行为契约不变。
   - 持久化保存 `messageDiv._knowledgeRefs` 以支持历史回放与悬浮预览。
2. `web/codex-ui.css`
   - 新增 `.ga-cite-strip`、`.ga-cite-pill`、`.ga-cite-popover`、`.ga-coplan-bar`、`.ga-coplan-chip`、`.ga-eco-ai-badge` 样式，遵循 WCAG AA 对比度与移动端触摸目标约束。

## 2. 验证命令与结果

- **测试命令**：
  - `python d:\green-agent\scripts\publish_wave14_1227.py build`
  - `python d:\green-agent\.dev-run\wave14_1227\check.py`
  - `python d:\green-agent\scripts\publish_wave14_1227.py preflight`
  - `python d:\green-agent\scripts\publish_wave14_1227.py apply`
  - `python d:\green-agent\scripts\publish_wave14_1227.py verify`
- **测试结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）**：
  - `wave14_unit`（`tests/test_wave14_frontier_ux_20261227.py`）：PASS（2.79s）
  - `staged_ux_studio_ui_20261218.cjs`：PASS（5.16s）
  - `codex_stream_ui_20261217.cjs`：PASS（7.73s）
  - `month_ui_20261219.cjs`：PASS（3.20s）
  - `travel_map_ui.cjs`：PASS（10.07s）
  - 线上与本地 20 项探针（`http://127.0.0.1:8001` 与 `https://greenagent.top`）：**20/20 PASS**，`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`，`status: "running"`。

## 3. 限制与下一步

- **证据分级**：本次验证为工程功能与线上服务可用性验证（`OFFLINE_SIM` / `REAL_SERVICE_TECH`），不包含自然人对照实验（`NATURAL_USER_HCI`）或实测减排收益（`MEASURED_CARBON`）。
- **下一步**：继续按 6 项方法论清单推进 **Wave 15（#2 渐进式 `card_preview` SSE 提前出卡 + 乐观打卡即时状态反馈）**。
