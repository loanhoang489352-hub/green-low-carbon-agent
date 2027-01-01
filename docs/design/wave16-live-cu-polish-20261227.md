# Wave 16 设计方案：真实线上 Computer-Use 发现的 6 项 P1/P2 深度修复（2026-12-27）

## 1. 背景与实测依据

对当前线上版本 `https://greenagent.top`（Wave 15 `20261227-033340-7068e5`）执行真实 Chrome Computer-Use 全流程巡检（桌面 `1440×900` + 移动端 `390×844`），确认 0 P0 崩溃、0 JS 报错、0 4xx/5xx 请求，同时精准暴露出 6 项直接影响用户体验与论文论证严谨性的 P1/P2 问题：

1. **P1-1 当轮显式“最环保/最低碳”意图被历史偏好覆盖**：用户问 `从北京西站到天安门怎么去最环保`，因 `one_turn_priority()` 仅做整句匹配，漏掉自然问句，导致回落到历史保存的 `舒适 67% / 减碳 0%` 权重，把 `自驾 (2.14 kg)` 排在 `公交+地铁 (0.31 kg)` 前面。
2. **P1-2 `chat_react` 知识/政策问答未输出 `knowledge_refs`**：`北京居民阶梯电价标准是什么？` 命中 `知识库(5)` 与 `本地关系(4)`，但 `chat_react` 返回 `EnhancedAgentResponse` 时漏传 `knowledge_refs`，导致前端 Perplexity `[1]` 内联引文胶囊与悬停 Popover 未渲染。
3. **P1-3 桌面宽屏 Split-Pane 活画布展开时左右重复渲染完整大卡**：`1440×900` 下左右栏同时展示两张完全相同的节能/出行卡片，同屏出现 3 个「确认方案」按钮。
4. **P2-5 严寒禁骑守卫下游文案与快捷芯片残留**：`weather.cycling_ok is False` 已拦截骑行，但 `route_handler.py` 第 385/456 行仅检查 `excluded_targets`/`excluded_modes`，仍输出「或骑行方案」与「今天不想骑行」快捷芯片。
5. **P2-6 纯政策/事实查询误挂无关行动脚手架**：`北京居民阶梯电价标准是什么？` 触发了 `chat_react` 默认 `unplug_standby`（睡前关电视插排）行动意图卡。
6. **P2-7 控制台 `iframe sandbox` 安全告警**：`#ga-ap-iframe`（仅加载同源 `/api/reports/` 受审计报告）同时配置 `allow-scripts` 与 `allow-same-origin` 触发 Chrome Console 警告。

## 2. 改动范围（共 4 个受管生产文件）

1. `src/agent/travel/route_handler.py`
   - 新增 `_infer_single_turn_travel_priority(message)`：识别自然句中明确的单轮低碳/省钱/省时诉求（如 `最环保|最低碳|最省碳|碳排最低|低碳优先|减碳优先|环保优先|最绿色`，排除否定表达），严格遵循 **`single_turn > standing`**，临时覆写 `work.arguments['weights']` 而不污染长期画像。
   - 在 `suggestions`（第 385 行）与 `_route_advice`（第 456 行）中将 `(data.get('weather') or {}).get('cycling_ok') is False` 纳入 `cycling_blocked` 判定，彻底消除严寒下的「或骑行」与「今天不想骑行」。
2. `src/agent/core.py`
   - 在 `chat_react` 中依据已召回的 `rags` 与 `ontology['hits']` 组装中文证据分级 `react_knowledge_refs`（`现行有效`/`历史口径`/`来源可查/时效待核`/`未核实`）并透传至 `EnhancedAgentResponse(..., knowledge_refs=react_knowledge_refs)`。
   - 新增 `_is_pure_fact_query` 判定（问询电价/水价/气价/标准/政策/补贴/规定/定义/几档/峰谷，且不含 `制定|规划|方案|帮我省|怎么省|推荐|行动|打卡`），在纯事实/政策问答中抑制无关 `behavior_scaffold` 与 `execution_plan`。
3. `web/index.html`
   - 在 `window.ArtifactCanvas` 中维护当前激活消息 `activeMsgEl`：活画布展开并展示该消息时，给消息添加 `.is-in-artifact-pane` 并在左侧插入一行轻量状态胶囊 `.ga-canvas-linked-pill`（`📌 方案已在右侧活画布打开 · 点击查看`）；关闭活画布或切换消息时立即恢复原卡片显示。
   - 移除 `#ga-ap-iframe` 上多余的 `sandbox="allow-scripts allow-same-origin ..."` 属性，同时在 `switchTab` 中保持同源 `/api/reports/` 路径白名单门禁，实现 0 Console Error + 0 Console Warning。
4. `web/codex-ui.css`
   - 在 `@media (min-width: 1180px)` 下，`.main-content.has-artifact-pane .message.is-in-artifact-pane .msg-slot-primary > .energy-card, .travel-card, .itinerary-card` 自动收起，仅展示 `.ga-canvas-linked-pill`，彻底消除桌面双卡重复。

## 3. 安全与不变量守卫

- **零长期画像污染**：单轮显式“最环保”仅作用于当轮 `work.arguments['weights']`，不覆写用户持久化权重。
- **同源门禁保留**：`#ga-ap-iframe` 仅允许加载 `/api/reports/` 同源受审计路径（非此路径拒绝赋值 `src`）。
- **零移动端与窄屏回归**：`1280px` 默认不自动展开活画布、移动端 `<1180px` 样式完全隔离。

## 4. 验证与回退

- **自动化验证**：
  - 新增 `tests/test_wave16_live_cu_polish_20261227.py`（覆盖单轮最环保压过历史舒适权重、严寒下游文案/芯片清理、`chat_react` `knowledge_refs` 透传与纯政策问答抑制 `behavior_scaffold`、前端双卡去重与无 sandbox 告警契约）。
  - 回归 Wave 12/13/14/15 单测 + 4 套 Playwright UI 套件。
- **线上核验**：受管发布并核验本地与公网 20/20 探针（`restarts={server:0,tunnel:0}`），再以真实 Chrome Computer-Use 复测场景 A/B/C 验证 0 报错、0 警告且 6 项修复全部生效。
- **回退方案**：保留 Wave 15（`20261227-033340-7068e5`）完整镜像与 25 库热备。
