# Wave 8 实施与发布记录：人因工程学减负与 D4/D5 热路径提速（2026-12-27）

- **设计依据**：`docs/design/first-principles-human-factors-v2-plan-20261227.md`（用户明确拍板「完全同意」，D4=A / D5=A / D6=A）
- **发布版本**：`20261226-162538-5f8ed6`（基线 `20261226-121921-bc7489`）
- **Manifest SHA256**：`23480d8bb0d302b00563d0cfb52bdcc637f5c654fbb7df90ce903fdb3b14c471`（686 files，8 targets，678 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（8 个受控发布目标文件）

1. **`src/agent/routing/router.py`（决策 D4=A）**：确定性规则（`is_green_knowledge_query` 及 `state_machine.handle` 明确指令）命中时直接短路跳过同步 `_jev()` 调用（保留 `GREEN_AGENT_DETERMINISTIC_SKIP_JEV=0` 一键回切对照），每轮立省 `1.2–3.0s`。
2. **`src/agent/routing/patterns.py`**：扩展 `KNOWLEDGE_REQUEST` 覆盖家电/节能口语 FAQ 问法（`几度|多少度|最省电|省电吗|费电吗|怎么调|怎么设|开几度|设几度`），零延迟确定性路由。
3. **`src/agent/loop/loop.py` + `src/agent/loop/deciders.py`（决策 D5=A）**：`GREEN_AGENT_LOOP_PARALLEL_GATHER` 默认开启 `'1'`；零个人代词的通用家电/节能 FAQ 自动剪枝跳过 `wiki.read` 与 `memory.recall`（省 2 次本地 I/O 与 ~35% prompt token）。
4. **`web/index.html`（人因 ROI #1 & #3）**：有交互卡片置顶时，`organizeAnswer()` 折叠阈值由 `1400` 降至 `220` 字（仅展示 1 句核心摘要，其余收进「展开详细文字解读」）；对话完成后自动收起 `#company-panel`，彻底释放 390px 移动端 180–280px 视口。
5. **`web/theory-showcase.js` + `web/utility-mixer.js`（人因 ROI #1）**：Studio Tab 1 传入 `compact: true` 隐藏重复 `.umx-list`（主卡片已原地实时重排），消除同屏双排行认知冗余。
6. **`web/codex-ui.css`（人因 ROI #5 & #6）**：`--cx-muted` 加深至 `#51665d`（对比度 `5.9:1` 达 WCAG AA）、`.feedback-btn` 常态透明度升至 `0.85`、正文 `.answer-body` 约束至 `680px` 最佳中文阅读行宽（~38 汉字/行）、粗指针触控控件统一 `min-height: 44px`。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- Python 回归：8 组核心套件（Wave 1–8 全部回归 + `test_central_loop_20261213.py`）全部通过（`12.25s`）。
- Playwright UI 契约：4/4 全绿（`staged_ux_studio_ui_20261218`、`codex_stream_ui_20261217`、`month_ui_20261219`、`travel_map_ui`）。
