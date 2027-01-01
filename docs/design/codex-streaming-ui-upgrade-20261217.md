# 前端 UI 与 Codex 级自然流式输出优化设计方案（2026-12-17）

## 1. 目标与背景

用户提出：**优化当前前端 UI，使流式输出体验达到类似 Codex 的自然流畅度**。

严格遵循行为与合规边界：本方案不反编译或逆向任何第三方闭源客户端二进制文件，而是基于公开、成熟的前端流式渲染与交互工程实践（自适应节拍缓冲、增量安全 Markdown 渲染、智能吸底防劫持滚动、微光状态与极简竖线轨迹、去气泡化编排与一体化输入区），结合对 `green-agent` 现有代码与真实浏览器（1280px / 390px）截图的逐项审计，直接消除当前造成卡顿、跳动与视觉冗余的 7 项具体根因。

---

## 2. 现状问题与代码依据（基于只读审计与基线截图）

基线截图留痕：`.dev-run/stream-one-bubble-20261212/{live-1280,trace-open-1280,live-390,trace-open-390}.png`（合成数据、零生产数据）。

| 编号 | 现象与体验短板 | 代码定位 |
|---|---|---|
| F1 | 公网 `polling` 模式以固定 `900ms` 轮询，一次回包内所有 `delta` 同步拼接后在单帧整块砸入页面，呈“静默 0.9s → 突兀跳出一大段”的抽搐感 | `web/stream-client.js:18, 268, 315` |
| F2 | 流式期间以纯文本 `TextNode` 输出原始 Markdown（裸露 `###`、`**`、`|`），完成瞬间通过 `streamBubble.replaceWith(deliveredMessage)` 暴力替换为格式化 DOM，引发剧烈闪跳与重排 | `web/index.html:4077, 4199, 4318` |
| F3 | 每帧强行 `box.scrollTop = box.scrollHeight`，用户在长回答流式输出期间向上回看会被 60fps 拉回底部 | `web/index.html:3820, 4202` |
| F4 | 流式状态条无动态微光/计时反馈；`.trace-panel.live` 残留 `margin-left: 44px` 导致轨迹在卡片内怪异右偏；双箭头+emoji 徽章喧宾夺主 | `web/chat-experience.css:81`, `web/index.html:2230-2254, 4188` |
| F5 | 助手消息为窄白底投影气泡，随字数动态变宽造成视觉抖动；桌面外圈灰边+三层顶部栏挤占正文高度；用户紫色笑脸头像与绿色主题冲突 | `web/visual-system.css:13-62`, `web/index.html:4950` |
| F6 | 流式期间底部输入框同时显示粉色 `■ 停止` 按钮与禁用的旋转发送按钮，390px 移动端挤压输入框占位符换行；代码块缺少复制按钮 | `web/index.html:2520-2522`, `web/chat-experience.css:185-190` |
| F7 | 2026-12-17 新上线的 `behavior_scaffold.if_then_plan` 行动执行意图卡尚未在聊天正文中通过渐进披露轻量呈现；移动端 `visual-system.css` 覆盖导致宠物悬浮遮挡聊天画布 | `web/visual-system.css:153`, `web/index.html:4296` |

---

## 3. 设计与实现范围

严格遵循 `green-agent-frontend` 技能约定：以聚焦、带缓存版本号的新模块承接 cohesive 改动，保留 `web/index.html` 全部既有 ID、`data-tab`、事件委托、API 契约与既有测试选择器。

### 3.1 新增与修改文件（前端静态资源 + 静态路由白名单注册，零后端业务协议破坏）

1. **后端白名单注册 `src/server/routers/system.py` & 资产测试 `tests/test_chat_experience_asset.py`**：
   - 将 `/codex-ui.css` 与 `/codex-stream.js` 注册到公共静态资产映射与无鉴权 `GET` 路由列表，并补充自动化资产服务测试。

2. **新增 `web/codex-stream.js`（`?v=20261217.1`）**：
   - **`SmoothStreamRenderer`（自适应 60fps 平滑流式渲染器）**：
     - 接收真实服务端 `delta`（绝不伪造文案），按队列积压动态调节每帧释放步长（小积压细腻自然、大积压平滑追赶控制延迟 `< 180ms`、`finish()` 与 `prefers-reduced-motion` 零延迟即时落盘）。
     - **流式安全增量 Markdown**：`formatStreamingMarkdown(text, formatContent)` 自动闭合未收尾的 ```` ``` ```` 代码围栏、未闭合的 `**加粗**` 与行内 `` `code` ``，按 ~45ms 节流增量更新 `.stream-text` 内部 HTML，保留 `.stream-text` 与 `.stream-caret` 契约，避免原始符号闪烁和结束瞬间剧烈重排。
     - **实时微光状态与计时器**：为 `.turn-live-status` 驱动秒表（`0.4s`、`1.8s`…）及活动状态标记（`data-active="true"`），结束后平滑隐去。
   - **`SmartAutoScroll`（智能吸底防劫持滚动器）**：
     - 监测 `#chat-container` 距底部距离（阈值 `56px`）：吸底时平滑跟随，用户主动上滑立即交还控制权并展示浮层按钮 `#scroll-bottom-btn`（`↓ 回到最新`）；点击或滑回底部重新吸底。
   - **代码块复制条与执行意图卡增强（`enhanceDeliveredMessage`）**：
     - 为每个 `<pre><code>` 注入语言标签与一键复制按钮。
     - 当 `personalization.behavior_scaffold.if_then_plan` 存在时，以轻量可折叠/紧凑卡片在正文后呈现“如果—那么”执行意图与应急替补（遵守渐进披露，普通回答零冗余）。

2. **新增 `web/codex-ui.css`（`?v=20261217.1`，加载于 `visual-system.css` 之后）**：
   - 全屏无灰边清爽桌面画布（`100dvh`、克制 hairline 分隔线、压缩顶部双栏高度释放垂直阅读空间）。
   - **Codex 风格开放式排版**：助手回复采用稳定全列宽开放式阅读流（最大 `820px` 居中，流式到完成零宽度跳动）；用户消息采用柔和右对齐胶囊卡片并去除突兀的紫色笑脸头像。
   - **微光状态条与极简竖线轨迹**：修正 `.trace-panel.live { margin-left: 0 }`；为运行中的 `.turn-live-status` 加入脉动绿点与文字微光扫过动画；`.trace-panel` 改为左侧极细时间轴与轻量圆点状态，去除视觉噪音；`.stream-caret` 改为柔和呼吸圆点而非生硬的 7px 矩形块。
   - **悬浮渐变输入区与单一发送/停止按钮切换**：输入区顶部加柔和渐隐遮罩；流式期间隐藏禁用中的 `.send-btn`（仅保留清晰醒目的 `.stop-btn`，不删除 DOM 节点以兼容测试），大幅改善 390px 移动端输入宽度；桌面端展示极简快捷键提示。
   - 保持 1440px / 1280px / 390px / 360px 零横向溢出、键盘焦点可见、最小触控热区与 `prefers-reduced-motion` 完整兼容，修复移动端宠物悬浮遮挡问题。

3. **修改 `web/stream-client.js`（`?v=20261217.1`）**：
   - 自适应轮询间隔：当上一轮 `poll` 收到 `delta` 事件时缩短为 `280ms`，运行步骤等待阶段 `480ms`，排队阶段 `900ms`（允许调用方通过 `pollIntervalMs` 覆写），将公网隧道模式下的首字与逐段延迟压缩近 3 倍。

4. **修改 `web/index.html`（最小化挂接）**：
   - 引入 `codex-stream.js?v=20261217.1`、`codex-ui.css?v=20261217.1`，更新 `stream-client.js?v=20261217.1`。
   - 将 `sendMessage`、`createStreamAppender` 的增量写入接入 `CodexStream.createRenderer(...)`（若脚本未加载自动回退至原 `TextNode` 逻辑），将自动滚动接入 `CodexStream.scroll`，在回复完成时调用 `CodexStream.enhanceMessage(...)`。
   - **严格保留既有函数签名与 DOM 契约**：`traceRowContent`、`traceHeadline`、`formatContent`、`organizeAnswer`、`.message.assistant.streaming .stream-text`、`.trace-panel.live`、`.send-btn`、`.stop-btn` 全部保持向后兼容。

---

## 4. 验证计划与回退方案

1. **自动化回归与浏览器真渲染核验**（Playwright Edge 无头实测）：
   - 运行既有全套聊天/流式/轨迹/停止/移动端回归测试：
     - `tests/chat_trace_ui_regression.cjs`
     - `tests/stream_one_bubble_20261212.cjs`
     - `tests/stream_progress_ui_20261115.cjs`
     - `tests/chat_experience_ui.cjs`
     - `tests/stop_confirmation_ui_20261206.cjs`
     - `tests/stream_framing_20261115.cjs`
     - `tests/test_stream_runs.py`
   - 新增专项浏览器验证 `tests/codex_stream_ui_20261217.cjs`：
     - 在 **1440px、1280px、390px、360px** 四种宽度下验证：① 轮询分批 delta 平滑渐进释放与流式 Markdown 实时格式化（无裸 `**`/`###` 闪烁）；② 用户上滑后不劫持滚动并出现“回到最新”按钮；③ 单一发送/停止切换无双按钮挤压；④ 代码块复制与 `if_then_plan` 行动意图卡呈现；⑤ 零控制台错误、零横向溢出。
     - 输出渲染截图并通过视觉逐张审阅。
2. **受管发布与公网核验**：
   - 在隔离测试全部通过后，基于当前线上 release `20261217-085819-41b931` 仅增量替换本批 `web/` 静态资源生成新冻结候选并校验非目标 SHA 不变，先备库再切换上线，核验 `https://greenagent.top` 首页、`/codex-ui.css`、`/codex-stream.js`、`/stream-client.js` 哈希一致与 `/api/ready` 返回 `200`。
3. **回退方案**：
   - 前端改动纯属静态资源，零数据库结构变更；如发现任何回归，切回 `.public-run/release.json` 至 `20261217-085819-41b931` 并重启受管服务即可秒级无损回退。
