# 专家模式：Agent 核心架构与双领域 HTML 报告深度优化设计（2026-12-24）

## 1. 目标与范围

基于 2026-12-24 专家组三路并行只读审计结论（HTML 报告与视觉设计专家、Agent 核心架构专家、线上实测与契约审计专家），在当前线上运行版本 `20261223-161440-e07da6`（`manifest_sha256=fd5f9fe657ed3cb3d2d8bfc0eb3114c49ac7bdafb93249855c421d267407aa51`，686 个受管文件，与工作区源码零差异）基础上，对 **Agent 推理/个性化/行为闭环核心层** 与 **家庭节能 + 低碳出行双领域独立 HTML 报告** 进行系统性深度升级，并完成隔离全量回归、多视口无头浏览器验收与受管上线。

严格边界（不可逾越）：
- **不修改 Jev 路由配置、模型与阈值**；**不静默修改 RAG 切块与三路检索排序权重**（遵循 [retrieval-evaluation-jev-learning-plan-2026-10-15.md](file:///d:/green-agent/docs/design/retrieval-evaluation-jev-learning-plan-2026-10-15.md)）。
- **不触碰论文文稿**（保持“暂停论文同步”约束）。
- **严格守卫既有安全与测试契约**：双 HTML 报告保持 100% 离线自包含（零外链请求）、严格 CSP、`≤ 512 KiB` 沙箱上限、Jinja2 自动转义与 `|tojson` 注入、零数据编造，且 100% 兼容现有 14 套报告测试与 28 套前端 UI 套件。
- **受管发布与一键回退**：基于 `20261223-161440-e07da6` 仅覆盖白名单目标文件构建新 release，保留 24 库在线热备及一键回退脚本。

---

## 2. 专家组审计核心发现（问题与依据）

### 2.1 HTML 报告与视觉交互审计发现
1. **家庭节能 HTML 报告（`src/agent/templates/energy_plan_report.html` + `src/agent/html_reporter.py`）**：
   - 内联完整 `tailwind.js`（`407,279 B`，占 `512 KiB` 沙箱上限的 **77.7%**），导致单个报告体积逼近红线（~450 KiB）、移动端 JS-JIT 解析产生样式闪烁（FOUC）、无 JS 时样式完全失效。
   - `src/agent/energy/handler.py` 落盘前未统一调用 `audit_html_artifact()` 做确定性安全与体积门禁检查。
   - 视觉语言割裂（顶部深绿编辑风 `.home-step` 与下方通用灰白 Tailwind 卡片冲突），**完全缺失 `@media print` 打印样式**与顶部章节导航。
   - 缺少真正的内联 SVG 数据可视化：年度节费/推荐分布仅用纯 `<div>` 细条；4 维效用模拟器（`#utility-sim-list`）缺少颜色图例（移动端无法悬停 `title` 查看各色代表维度）；峰谷电价模拟器缺少 24 小时峰谷时段可视化条。
2. **低碳出行 HTML 报告（`src/agent/templates/travel_plan_report.html` + `src/agent/travel_reporter.py`）**：
   - 无内联 SVG 图表与多日行程节点图：对比区仅纯文本行，拖动 `#w-carbon/#w-time/#w-cost/#w-comfort` 滑块重排时缺少可视化效用进度条与相对基准差值徽标（如 `-24 分钟` / `-0.6 kg`）。
   - `[data-focus]` 快捷聚焦按钮未同步 `.active` 与 `aria-pressed` 视觉激活态；不可比较维度滑块缺少“数据不足·不计分”视觉提示。
   - 6 门禁校验结果埋在折叠 `<details id="audit">` 内，缺少一目了然的 `G1–G6` 校验印章条；缺少一键打印/导出 PDF 按钮与排版优化。
   - **关键契约**：`test_expert_travel_report_1220.py` 严格断言 `html.count("<script>") == 1`，全部交互 JS 必须保持在单个 `<script>` 标签内。

### 2.2 Agent 核心架构与行为闭环审计发现
1. **节能确认态丢失 `llm_explanation` 且推理缺乏行为阶段/障碍感知（`src/agent/energy/handler.py`、`src/agent/llm_reasoner.py`、`src/agent/energy/response.py`）**：
   - `plan_stage == 'confirmed'` 时 `EnergyHandler.execute()` 命中 `matching_draft()` 直接短路返回，未从草案恢复 `llm_explanation`，导致最终确认回复和生成的 **家庭节能 HTML 报告** 中 `llm_explanation` 为空字符串。
   - `reasoner.explain()` 在 `_attach_behavior()` 之前调用，`PROMPT_EXPLAIN` 完全看不到用户的 TTM 行为阶段（无意向→维持）、当前 `BarrierAdaptation` 障碍状态和难度阶梯，导致理由千篇一律。
   - `energy/response.py:chat_summary()` 将个性化 `explanation` 硬截断到 `100 / 160` 字，限制了高质量自然解释的表达。
2. **`ContextPack` 重复声明头浪费 Token 且配额僵化（`src/agent/context_pack.py`）**：
   - 每个非空段（`task`/`profile`/`working_memory`/`memories`/`wiki`/`knowledge`/`experience`）重复拼接相同 ~280 字的 `_NOTICE` 声明，单轮白白消耗 ~1,500–1,800 字符上下文预算；且空段配额未动态回收给有效内容段。
3. **ReAct 行为脚手架错绑与 `max_steps` 反思盲区（`src/agent/core.py`、`src/agent/tool_dispatcher.py`、`src/agent/behavior_closure.py`）**：
   - `core.py`（`chat_react`）对非出行轮硬编码 `primary_action_id="ac_temp_26"`，而 `_IF_THEN_LIBRARY` 实际键名为 `"ac_temp_up_1c"`，导致始终退化为通用模板；且 `_IF_THEN_LIBRARY` 仅覆盖 9 个固定行动 ID。
   - `tool_dispatcher.py` 在 `max_steps` 耗尽强制综合回答时跳过了 `reflect_and_revise`，恰恰在最容易出现部分/无依据结论的边界失去了反思守卫。
   - `chat_react` 正常返回时 `suggestions=[]`，缺乏引导下一步行动的快捷建议。

---

## 3. 详细技术方案

### 3.1 Agent 核心架构与行为闭环升级
1. **节能草案→确认态 `llm_explanation` 持久化与行为上下文注入**：
   - `src/agent/energy/handler.py`：
     - 将草案阶段生成的 `llm_explanation` 与 `llm_reasoner_meta` 一并持久化在 `state['energy_draft_explanation']`（绑定 `plan_id`），在 `confirmed` 短路确认命中同 `plan_id` 草案时自动恢复至 `work.llm_explanation` 与 `work.llm_reasoner_meta`，确保确认态对话与 HTML 报告均携带完整、经防幻觉校验的个性化解释。
     - 在 `execute()` 调用 `reasoner.explain()` 前，轻量读取用户 TTM 阶段（`behavior_stage`）、近期 `BarrierAdaptation` 障碍提示与难度阶梯摘要，作为只读 `behavior_context` 传入 `reasoner.explain()`。
     - 生成家庭节能 HTML 报告后，强制调用 `audit_html_artifact(html)`，未通过则拒绝落盘并记录明确降级状态；通过则将脱敏审计摘要写入 `personalization_info['html_sandbox_audit']`。
   - `src/agent/llm_reasoner.py`：`explain()` 支持可选 `behavior_context` 参数，在 `PROMPT_EXPLAIN` 中以简明 `[行为阶段与障碍参考]` 区块引导语气与微步设计（绝不编造新数值，仍经 `AntiHallucinationGuard` 校验）。
   - `src/agent/energy/response.py`：`chat_summary()` 将 `explanation` 截断上限由 `100 / 160` 字放宽至 `280 / 360` 字，并在 `draft` 阶段按 TTM 行为阶段微调首行导语（不提前泄露仅限 `confirmed` 的打卡/滑块控件）。
2. **`ContextPack` 声明头去重与动态空段配额回收（`src/agent/context_pack.py`）**：
   - 在 `ContextPack.render_messages()` 中：仅在首个非空上下文段前附加一次共享 `_NOTICE` 边界声明（后续段不再重复 280 字声明），直接减少 ~1,200–1,800 字符冗余消耗。
   - 新增动态配额弹性重分配：当 `working_memory` / `wiki` / `experience` 为空时，将其闲置字符预算按比例回补给非空的 `knowledge`（上限放宽至 `3600`）与 `memories`（上限放宽至 `1600`），同时保持 `task` 最高优先级与所有脱敏/边界标记不变。
3. **ReAct 反思补全、行动库扩容与上下文建议（`src/agent/tool_dispatcher.py`、`src/agent/behavior_closure.py`、`src/agent/core.py`）**：
   - `src/agent/tool_dispatcher.py`：`max_steps` 耗尽生成最终回答后，若 `reflect=True` 且存在已执行工具，执行一次 `reflect_and_revise`（异常或预算不足时优雅降级保留原回答）。
   - `src/agent/behavior_closure.py`：扩容 `_IF_THEN_LIBRARY`（新增 `ac_temp_26` 别名、照明 LED、待机插线板、冰箱 4℃、洗衣机冷水、热水器定时、烹饪盖锅盖、高铁替代短途航班、短途步行、共享单车通勤等高频行动条目）。
   - `src/agent/core.py`：`chat_react` 根据实际工具结果与回答内容动态解析 `primary_action_id` 与 `primary_action_title`（消除硬编码 `ac_temp_26`），并在 `suggestions` 为空时生成 2–3 条贴合当前工具/主题的下一步微行动建议。

### 3.2 家庭节能 HTML 报告编辑级重设计（`src/agent/templates/energy_plan_report.html` + `src/agent/html_reporter.py`）
- **移除 407 KiB `tailwind.js`，构建 ~14 KiB 统一编辑风设计系统 CSS**：
  - 统一配色体系：深林绿主色 `#0d3b33`、鼠尾草纸底 `#f4f7f5`、纯白内容卡 `#ffffff`、细线边框 `#d5e2dc`、等宽数字 `font-variant-numeric: tabular-nums`、暖琥珀 `#b45309`（费用/提醒）、青绿 `#0f766e`（碳减排）、靛蓝 `#4338ca`（舒适度）。
  - 报告体积由 **~450 KiB 骤降至 ~40–50 KiB（缩减 ~90%）**，零 FOUC、无 JS 亦可优雅降级阅读。
- **新增内联 SVG 数据可视化（零外链、严格诚实）**：
  - **本周行动进度环形图（Inline SVG Donut）**：随 `[data-action-check]` 勾选实时更新弧长与百分比。
  - **年度节费/减碳横向对比 SVG 图表**：对可量化项绘制带数值标签的对比柱条；对缺失估算项显式渲染虚线空轨 + “暂不估算”，绝不造假。
  - **4 维效用模拟器图例 + 堆叠条升级**：在 `#utility-sim-list` 上方增设 `省钱 / 减碳 / 舒适 / 少折腾` 显式彩色图例与单条得分数值，移动端免悬停直读。
  - **24 小时峰谷电价可视化时间轴**：在峰谷与国补计算器中展示谷段/平峰段 24h 彩色时间带及峰谷对比条。
- **导航、打印与 100% 契约兼容**：
  - 顶部粘性章节跳转栏（`今日行动`、`方案对比`、`偏好试算`、`峰谷与国补`、`障碍与提醒`、`数据溯源`）+ 一键「打印 / 导出 PDF」按钮 + 完整 `@media print` 样式。
  - 100% 保留 `.home-step`、`.home-meta summary`、`#home-time`、`#home-count`、`#btn-energy-ics`、`#home-status`、`[data-home-fallback]`、`[data-variant-tab]`、`[data-variant-panel]`、`[data-action-check/toggle/row/title]`、`[data-progress-percent/bar]`、`[data-completed-count]`、`#utility-sim-list`、`#ew-cost/carbon/comfort/effort`、`#sim-valley/ac/sub`、`#sim-out-tou/ac/sub`、`[data-eb]`、`#energy-barrier-tip`、`[data-report-reply]`、`[data-report-feedback]` 等全部既有 DOM 钩子与键盘无障碍行为。

### 3.3 低碳出行 HTML 报告编辑级与可视化升级（`src/agent/templates/travel_plan_report.html` + `src/agent/travel_reporter.py`）
- **保持单 `<script>` 标签契约（`html.count("<script>") == 1`）与严格离线 CSP**。
- **视觉升级与 6 门禁印章条**：
  - 升级 Hero 登机牌式卡片排版（与节能报告共享深林绿+鼠尾草纸设计语言），在顶部直接呈现视觉化 `G1–G6` 校验徽章条（严格按真实布尔门禁着色，仅 6/6 全真才显示“6/6 门禁全过”）。
  - 增加紧凑“个性化依据”徽标条（仅展示公开脱敏的偏好方向与城市碳普惠提示，绝不泄漏私有 `evidence_span`）。
- **多维可视化对比条与动态重排反馈**：
  - 在 `#route-list .route-row` 内新增实时可视化效用得分进度条（`0–100`）与用时/费用/碳排横向比较条；拖动 `#w-carbon/#w-time/#w-cost/#w-comfort` 或点击 `[data-focus]` 时，实时高亮激活态按钮（`.active` + `aria-pressed`），并在每条候选上展示相对原推荐的差值徽标（如 `-18 分钟`、`+¥4`、`-0.5 kg`）。
  - 不可比较维度显式标注“数据不足·不计分”徽标。
- **多日行程内联 SVG 站点顺序图**：
  - 当 `itinerary=True` 且当日存在已核验地点时，由 `travel_reporter.py` 生成响应式内联 `<svg>` 编号节点串联图，并标注诚实说明“已核验地点顺序示意，非道路地图”。
- **打印/导出 PDF 支持**：
  - 增设「打印 / 导出 PDF」按钮（高度 `≥ 44px`）与优化后的 `@media print` 样式，确保 360/390/1280/1440px 全视口零水平溢出。

---

## 4. 受管变更文件清单（基于线上基线 `20261223-161440-e07da6`）

1. `src/agent/energy/handler.py`（草案→确认态 `llm_explanation` 持久化恢复、TTM/障碍上下文前置注入、HTML 报告 `audit_html_artifact` 门禁）
2. `src/agent/energy/response.py`（放宽 `explanation` 截断上限、草案阶段 TTM 导语微调）
3. `src/agent/llm_reasoner.py`（`explain()` 注入只读行为阶段与障碍参考区块）
4. `src/agent/context_pack.py`（声明头去重与空段动态配额回收）
5. `src/agent/tool_dispatcher.py`（`max_steps` 耗尽路径补齐 `reflect_and_revise`）
6. `src/agent/behavior_closure.py`（扩容 `_IF_THEN_LIBRARY` 行动条目与别名）
7. `src/agent/core.py`（`chat_react` 动态绑定主行动 ID 与上下文下一步建议）
8. `src/agent/html_reporter.py`（移除 `tailwind.js` 内联依赖、补充峰谷 24h 结构化数据与可视化数据）
9. `src/agent/templates/energy_plan_report.html`（~14 KiB 统一编辑风 CSS、SVG 进度环与柱图、4 维效用图例、24h 峰谷时间带、跳转导航与打印样式）
10. `src/agent/travel_reporter.py`（6 门禁印章数据、多日行程内联 SVG 节点顺序图生成）
11. `src/agent/templates/travel_plan_report.html`（统一编辑风排版、6 门禁印章条、动态效用/多维对比柱图与差值徽标、预设按钮激活态、打印样式，严格单 `<script>`）

---

## 5. 验证与回退方案

- **专项新增测试**：`tests/test_expert_agent_and_reports_20261224.py`（验证节能确认态保留 `llm_explanation`、行为上下文注入、节能报告 `audit_html_artifact` 门禁且体积 `< 80 KiB`、无 `tailwind.js`、出行报告单 `<script>` + SVG 行程节点图 + 6 门禁印章、`ContextPack` 单次声明头与动态配额、`chat_react` 行动绑定与 `max_steps` 反思）。
- **全量报告与 UI 回归**：运行 `tests/test_expert_travel_report_1220.py`、`tests/expert_energy_report_1220.cjs`、`tests/enterprise_ui_reports_20261217.cjs`、`tests/energy_report_ui_20261206.cjs`、`tests/travel_report_ui_20261115.cjs` + 完整 `primary` / `related` / `company` Python 与 28+ 组 Node/Playwright 套件（均在隔离候选环境执行，零生产写入）。
- **受管发布与一键回退**：新建 `scripts/publish_expert1224.py`（基线 `20261223-161440-e07da6`），执行 `build → check → preflight → apply → verify`；24 库热备 + 双端 18 项核验；如异常 30 秒内 `rollback` 切回 `20261223-161440-e07da6`。
