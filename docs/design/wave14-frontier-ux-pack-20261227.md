# Wave 14 设计方案：Perplexity 行内断言引用、Magentic-UI Co-Planning 胶囊、行内纠偏与绿色算力徽章（2026-12-27）

## 1. 目标与方法论依据

依据 [agent-ux-methodology-survey-20261227.md](file:///d:/green-agent/docs/research/agent-ux-methodology-survey-20261227.md) #3–#6：
1. **Perplexity 式行内断言引用 `[1]` + 悬停溯源卡（#3）**：将回答正文中的 `[来源 N]` / `[N]` 与 `knowledgeRefs` 自动绑定为按证据权威度着色的行内上标芯片（绿=`现行有效`、琥珀=`历史口径`、灰=`未核实`），悬停/聚焦即弹出溯源预览卡片并支持直达来源链接。
2. **Magentic-UI 式 Co-Planning 可编辑条件胶囊条（#4）**：在节能/出行卡片顶部渲染 1 行紧凑可点击条件胶囊（如 `切换省钱` / `切换减碳` / `切换少折腾`、`严寒禁骑守卫已开启`），点选胶囊零打字一键重算。
3. **运行中可输入纠偏提示（#5）**：长任务执行期间保持输入框可编辑并提示「运行中可随时输入补充约束，点击停止后即可改发」，避免锁死输入打断思路。
4. **CHI 2026 *HCI-TERRA* 绿色算力微徽章（#6）**：当本轮命中确定性快路径、共享 FAQ 缓存或证据剪枝（`answer.cached` / 跳过冗余 Jev）时，在 `.msg-slot-meta` 诚实展示 `🌱 绿色省算` 微徽章，呈现双维可持续。

## 2. 改动范围（2 个前端文件）

- `web/index.html`
- `web/codex-ui.css`

## 3. 验证与回退

- 隔离验证：`tests/test_wave14_frontier_ux_20261227.py` + `tests/staged_ux_studio_ui_20261218.cjs` + `tests/codex_stream_ui_20261217.cjs` + `tests/month_ui_20261219.cjs` + `tests/travel_map_ui.cjs`。
- 受管发布：`scripts/publish_wave14_1227.py`（基线 `20261227-031753-3cbe5a`，保留 25 库热备，支持一键 `rollback`）。
