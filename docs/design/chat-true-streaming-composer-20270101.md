# 聊天页现代 Composer 重构、端到端真流式输出与流式显化设计方案（2027-01-01）

## 1. 目标与范围
1. **清理聊天页无用摆设 + 现代 Composer 与欢迎页重构**：
   - 清理空壳/重复装饰元素（`.welcome-pet` 冗余节点、重复底部提示条、输入栏左侧拥挤的孤立按钮、无浏览器语音支持时的无效语音按钮）；
   - 重构双层圆角 Composer 卡片：顶部已挂载 `@`/`/` 上下文与技能 chip 条、多行输入框（占位提示 `输入 @ 引用画像、历史对话、政策/知识等上下文；输入 / 触发技能或编排包`）、左下角实用状态区（`智能路由` 模式切换 pill / `N 项知识/画像` 上下文选择器 pill / 真实后端当前模型 pill）、右下角操作区（SVG 上下文占用环形进度条 + hover/focus tooltip、`/` 快捷命令双栏面板、`@` 引用浮层、条件可用语音按钮、品牌色发送/停止生成按钮）；
   - 重构空态欢迎页为清爽 3 列低碳场景卡片（低碳出行规划 / 家庭节能改造 / 低碳政策与碳排解读，每卡 3 条无虚构敏感画像的真实提问）。
2. **后端端到端真流式重构（零伪流式、`time.sleep` 严禁）**：
   - 在 `src/llm/client.py` 新增 `chat_stream_with_tools()` 支持 OpenAI-SDK 兼容接口的真流式文本 + 工具调用增量解析，并在每个 chunk 校验 `cancel_event` / `checkpoint_current_run()`，取消时立即关闭上游流并抛 `JobCancelled`；
   - 重构 `src/agent/tool_dispatcher.py`：`if not tools:`、`for step in range(1, max_steps + 1):` 与 `max_steps` 收尾三处阻塞 `.chat()` 改为真流式 `chat_stream` / `chat_stream_with_tools`，删除伪流式 `splitlines()` 事后切片循环；
   - 重构 `src/agent/energy/handler.py` 节能说明生成入口支持真流式 `chat_stream`；
   - 在 `src/server/stream_runs.py` 与 `src/server/routers/runs.py` 补充结构化实时事件：`stage`、`tool_start`/`tool_done`、`delta`、`context_usage`（基于 `context_budget` 真实 Token 估算与窗口上限，绝不写死假值）、`done`/`error`/`cancelled`，SSE 禁用缓冲并逐帧 `flush()`。
3. **前端流式显化与智能交互**：
   - 在 `web/stream-client.js`、`web/chat-composer-v2.js`、`web/chat-composer-v2.css`、`web/codex-stream.js` 与 `web/index.html` 打通实时阶段脉冲条（完成后优雅收起为可展开摘要胶囊）、`requestAnimationFrame` 合并渲染增量 Markdown + 柔和呼吸光标（`done`/`cancelled` 移除光标，中断附「已停止生成」标注）、智能跟滚与「回到底部」按钮、以及 `context_usage` 实时驱动 Composer 右下角环形进度条。

## 2. 边界、验证与回退
- **本地隔离验收（本轮不上线、不 `git push`）**：
  - Python 隔离回归：保留既有 451 项零回归 + 新增 `tests/test_true_streaming_20270101.py`（多 chunk 增量顺序到达、非整段吐出、`stage`/`context_usage` 事件顺序、`cancel_event` 真中断上游流不继续消费）；
  - Playwright 4 视口 E2E（`tests/chat_stream_ui_20270101.cjs`）：覆盖 `1280×800`、`360×740`、`1440×900`、`390×844`，验证分片 SSE 首片即渲染+光标+阶段条、停止生成保留已输出内容、`/` 双栏命令面板（4 Tab + `Tab`/`↑↓`/`Enter`/`Esc`）、`@` 引用挂载 chip、上下文环形进度条动态更新与 tooltip、3 列欢迎页与移动端零溢出，并保存截图至 `.dev-run/chat-stream-ui-20270101/`。
- **回退方式**：所有修改均在本地工作树（基线已提交于 `6e93f3a`），未触碰线上受管版 `20270101-141635-3c679a` 与 `data-prod`。
