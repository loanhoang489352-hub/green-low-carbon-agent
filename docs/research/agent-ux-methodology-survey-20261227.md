# 2025–2026 前沿 Agent UX 方法论与业界可借鉴实践调研报告（2026-12-27）

- **检索日期**：`2026-12-27`
- **调研目标**：系统调研 2025–2026 年工业界标杆产品与顶会（CHI 2025/2026）Agent UX 方法论，逐项对照 `green-agent`（当前线上 Wave 12 `20261227-024849-285702`）找出**高 ROI、零增预算、可直接落地**的体验突破点，并为后续论文第 2/3/4 章沉淀可复核文献与设计依据。

---

## 一、六大核心方法论与业界标杆全景

| 方法论 / 标杆 | 代表来源（检索日 `2026-12-27`） | 核心理念 | 对 `green-agent` 的直接启发 |
|---|---|---|---|
| **1. Co-Planning & 分级风险门禁** | Microsoft Research **Magentic-UI**（arXiv / Microsoft Research, 2025） | 最优 Agent 不是“最自治”，而是**“最可协同控制”**。六大机制：Co-Planning（执行前可视化编辑蓝图）、Co-Tasking、Multi-Tasking、Action Guards（按风险分级：只读自动、可逆轻确认、不可逆硬审批）、长期记忆、Plan Learning。 | `green-agent` 已有草稿→确认门禁与 1-Shot 批量选站，但**尚缺执行前可编辑蓝图（如直接勾选/取消某项节能行动或调整出行天数/预算再算）**。 |
| **2. Split-Pane Artifact 工作台** | **Claude Artifacts / Claude Code**、**OpenAI Codex**（2025–2026） | 将**对话流（左栏）**与**活的可交互交付物（右栏 Artifact：地图/节能方案/HTML 报告）**物理分离；交付物原地增量更新，而非每轮在聊天流里重复刷出 1,500px 新卡片。 | 目前 `green-agent` 仍把卡片、地图、Studio Dock 塞在单列聊天流里，多轮迭代后历史卡片堆叠、移动端需滑 4–6 屏；桌面端引入**右侧固定 Artifact 活画布**可彻底脱离“纯文本聊天框”。 |
| **3. A2UI + AG-UI 受控组件流** | Google **A2UI**、CopilotKit **AG-UI**、Vercel AI SDK **Generative UI**（2025–2026） | 区分 **AI State**（服务端推理状态）与 **UI State**（客户端受控组件目录）；通过 `parts` / `card_preview` / `surface_patch` 增量流式渲染组件，避免 `replaceWith()` 整块闪跳（Layout Thrashing）与随意排版。 | Wave 2/8 已有骨架屏与卡片置顶，但仍等整轮 `done` 才 `replaceWith`；引入**真正的工具完成即出卡（`card_preview`）+ 乐观更新（Optimistic UI）**可将节能体感 TTFT 从 10s 压至 `<0.35s`。 |
| **4. 渐进披露 × 可中断纠偏 × 信任校准** | Agentic UX Patterns（`agentic-design.ai` / `aiuxdesign.guide` / `shapeof.ai`, 2025–2026） | **3 层渐进披露**（1 句摘要 → 可展开计划树 → 深度审计日志）；**执行中行内纠偏（Inline Steering）**（无需取消整轮即可中途插话加约束）；**信任校准（Trust Calibration）**（用内联置信/证据标识防止盲信或一错弃用）。 | 我们在 Wave 7/8/12 已做好证据中文化与卡片下正文折叠，但**长任务（如 15s 出行编排）仍只能硬点“停止”重来，缺少“中途插话纠偏”与可视化置信条**。 |
| **5. 断言级引用与悬停溯源** | **Perplexity** & AI Research UIs（2025–2026） | 从文末堆砌“参考依据 · 8 项”转向**行内上标 `[1]` 绑定具体数值/结论 + 悬停卡片展示来源权威度与原文摘录**，直击幻觉与可信度焦虑。 | `green-agent` 已有强证据分级（`现行有效`/`历史口径`/`未核实`），若升级为**行内 `[1]` 气泡 + 悬停出处卡**，专业感与论文“可核验性”呈现立刻提升一个量级。 |
| **6. 价值对齐共情 > 碳足迹羞辱** | **CHI 2025/2026**（*OceanChat*, MIT; *HCI-TERRA* Workshop, SIGCHI） | 顶会大样本研究（$N=900$）证实：单纯堆砌抽象碳克数或“碳羞辱”会拉大知行鸿沟；**将低碳行动映射到用户自身在意的价值（省钱、舒适、省时、健康）+ 共情对话 + 承认现实结构性约束（预算/天气/家人）**才真正提升采纳意愿；同时 *HCI-TERRA* 提出**“双维可持续”**（既引导用户低碳，也让 Agent 自身省算力/省 token 透明可见）。 | 与 `green-agent` 的多属性效用（省钱/减碳/舒适/省力）、Wave 10A Thompson Sampling 价值切入臂、Wave 12 严寒天候守卫高度契合；可进一步增加**“本轮为你省下 X 次模型调用/算力能耗”绿色算力微徽章**呼应 CHI 2026 *HCI-TERRA*！ |

---

## 二、最值得 `green-agent` 立刻借鉴的 Top 6 落地改造（按 ROI 排序）

1. **[ROI #1] 桌面端 Split-Pane 活画布（借鉴 Claude Artifacts / Codex）**
   - 桌面宽屏（`≥ 1180px`）自动开启右栏「活方案画布」（固定展示当前最新的家庭节能卡片/高德交互地图/实时 HTML 报告预览），左栏保持清爽的 Codex 极简对话流；用户说“太冷了改坐地铁”或拖动权重滑块时，**右栏原地平滑更新**，彻底告别聊天流刷屏与反复上下翻找。
2. **[ROI #2] 真正的 `card_preview` 渐进式流式出卡 + 乐观交互（借鉴 A2UI / AG-UI / Vercel AI SDK）**
   - 后端 `EnergyPlanner`（40ms）与高德路径返回后，通过 SSE/Long-Poll 立即推送 `card_preview` 渲染卡片/地图，再流式输出 2 句个性化解读，彻底消除 `replaceWith()` 跳动与 10s 黑箱等待；打卡/遇阻点击先本地乐观变绿，失败再回滚。
3. **[ROI #3] Perplexity 式行内断言引用 `[1]` + 悬停溯源卡**
   - 把文末折叠的 `参考依据 · 8 项` 升级为正文内可点击/悬停的 `[1]` 权威度小标（绿=现行有效国标/发改委，灰=待核实），悬停即见出处链接与证据摘录。
4. **[ROI #4] Magentic-UI 式执行前轻量 Co-Planning 蓝图条**
   - 多日游或节能精算前，展示 1 行可编辑胶囊（`城市: 南京 | 天数: 1天 | 偏好: 低碳 | 排除: 严寒骑行`），用户点任意胶囊原地微调即可重算，零多轮打字。
5. **[ROI #5] 执行中行内纠偏（Inline Steering）**
   - 10–15s 长任务运行中，输入框不锁死，提示「运行中可随时补充约束（如：不坐公交、预算500）」，下一工具步自动吸收或优雅重启，而非粗暴中断。
6. **[ROI #6] CHI 2026 *HCI-TERRA*「双维可持续」与共情价值切入**
   - 用 Wave 10A `ContextualFramingBandit` 自动选择“省钱/舒适/省时/减碳”共情首句（避免冰冷碳说教），并在折叠元信息中展示本轮通过确定性快路径/共享缓存节省的模型调用次数（绿色 AI 算力透明度）。

---

## 三、外部参考来源（检索日期 `2026-12-27`）

- Microsoft Research, *Magentic-UI: Towards Human-in-the-Loop Agentic Systems* (arXiv / Microsoft Research, 2025)
- Google *A2UI (Agent-to-User Interface)* Specification (`a2ui.org`, 2025–2026) & CopilotKit *AG-UI Protocol* (`copilotkit.ai`, 2025–2026)
- Vercel AI SDK *Generative UI / `useChat` Parts & Optimistic UI* (`ai-sdk.dev`, 2025–2026)
- Agentic UX Pattern Libraries: `agentic-design.ai`, `aiuxdesign.guide`, `shapeof.ai`, `aiuxplayground.com` (2025–2026)
- CHI 2025/2026 Sustainable HCI & LLM Agents: *OceanChat* (MIT / arXiv, $N=900$); *HCI-TERRA: HCI Towards Environmentally Responsible AI* (SIGCHI, CHI 2026)
