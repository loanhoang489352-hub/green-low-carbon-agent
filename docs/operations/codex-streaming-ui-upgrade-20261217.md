# 前端 UI 与 Codex 级自然流式输出优化实施与上线记录（2026-12-17）

- **对应设计文档**：`docs/design/codex-streaming-ui-upgrade-20261217.md`
- **当前状态**：**已实现、已隔离浏览器四宽度验证、已受管发布上线并公网 SHA256 核验通过**
- **线上受管版本**：`release_id = 20261217-225720-1e34cf`，`run_id = 2f6e6df629334349a4d18234431ed381`，公网地址 `https://greenagent.top`
- **回退版本**：`20261217-085819-41b931`（旧 `release.json` 备份位于 `.dev-run/codex-stream-ui-20261217/release.json.prev-20261217-085819-41b931`）

---

## 一、实际改动清单（严格限定 5 个运行时文件 + 2 个测试文件）

| 文件 | 变更内容 | 冻结候选 SHA256 |
|---|---|---|
| `web/codex-stream.js`（新增） | 60fps 自适应节拍流式释放器 `CodexStream.createRenderer`、流式安全增量 Markdown 闭合渲染、防 60fps 滚轮劫持的 `SmartAutoScroll` + 浮动“回到最新”胶囊、代码块语言头与一键复制、2026-12-17 `behavior_scaffold.if_then_plan` 行动执行意图卡呈现 | `5c0501c6d0a0a7c9126af9285bc076f2bed282e8238f73e156591f367dc0ef54` |
| `web/codex-ui.css`（新增） | 全视口无灰框工作台、极简浅色侧栏与收敛顶栏、助手开放式全列宽排版（消除流式变宽抖动）、用户右对齐柔色胶囊（移除违和紫色卡通头像）、微光状态条与实时耗时计时、柔和呼吸圆点光标、修复 `.trace-panel.live` 44px 左偏 bug 并改为极简竖线轨迹、悬浮渐变输入区与单一发送/停止切换、移动端防遮挡适配 | `713ef9ad6f4ac0f438abefa064ad008e9171ca431339572bba59421d1cb441a3` |
| `web/stream-client.js` | `poll` 轮询模式由固定 `900ms` 改为自适应：`delta` 活跃流式期间 `280ms`、工具步骤等待 `480ms`、排队阶段 `900ms`，公网隧道分片延迟缩短约 3 倍 | `22db07cbda9ac6a2fb144d9b30092053927586a8744329980898651ccc7c0225` |
| `web/index.html` | 挂载 `codex-stream.js?v=20261217.1`、`codex-ui.css?v=20261217.1` 与 `stream-client.js?v=20261217.1`；将 `sendMessage` 与 `createStreamAppender` 接入平滑流式渲染器与智能滚动；保留 `formatContent` 语言标签及全部既有 DOM/API 契约 | `ae43db119ff58943c719bfbd6f8d545a174868a5bac4dc4f70137d07d7714524` |
| `src/server/routers/system.py` | 在公共静态资产映射与免鉴权 GET 路由白名单中注册 `/codex-ui.css` 与 `/codex-stream.js` | `3c9dd4016e91534b28d6a128fc5904a3bd6b818d470392146744ac9e38f61815` |
| `tests/test_chat_experience_asset.py` | 新增 `/codex-ui.css` 与 `/codex-stream.js` 公共服务断言 | 测试文件（不进生产包） |
| `tests/codex_stream_ui_20261217.cjs`（新增） | 1440px / 1280px / 390px / 360px 四宽度无头 Edge 全链路流式、增量 Markdown、智能滚动、单停止按钮、复制按钮、执行意图卡与自适应轮询验证 | 测试文件（不进生产包） |

---

## 二、验证命令与实测结果

1. **Python 资产与持久化流式回归**：
   - 命令：`.venv\Scripts\python.exe -m pytest -q tests\test_chat_experience_asset.py tests\test_stream_runs.py tests\test_stream_atomic_delta_20261115.py`
   - 结果：**`42 passed in 7.04s`**（0 失败）。
2. **无头 Microsoft Edge 浏览器全宽度验收**（全部基于合成隔离夹具，零真实用户数据与外部 API）：
   - `node tests\codex_stream_ui_20261217.cjs`：**PASS**（1440 / 1280 / 390 / 360px 零横向溢出、零页面异常；活跃流式轮询实测间隔 `283–291ms`，工具等待 `484–497ms`；流式期间 `.stream-text` 实时呈现 `<h3>`/`<strong>` 无裸 `###`/`**`；`.trace-panel.live` 左边距 `0px`；流式期间 `.send-btn` 自动隐藏仅保留 `.stop-btn`；上滑解除吸底且不劫持滚动，点击“回到最新”平滑复位；代码块复制与 `行动脚手架 · 准备` 卡片通过）。
   - `node tests\chat_trace_ui_regression.cjs`：**PASS**。
   - `node tests\stream_one_bubble_20261212.cjs`：**PASS**（1280px / 390px 单气泡状态、实时轨迹与增量）。
   - `node tests\chat_experience_ui.cjs`：**PASS**（新会话、续聊、刷新隔离、显式历史、失败重试、语义块/防 XSS/报告可见、桌面/手机零溢出）。
   - `node tests\stream_framing_20261115.cjs`：**PASS（10/10）**。
   - 渲染截图已逐张人工视觉核验：`.dev-run/codex-stream-ui-20261217/{streaming-desktop-1280,settled-desktop-1280,streaming-mobile-390,settled-mobile-390}.png`。
   - 注：两条历史旧测试存在与本改动无关的既有基线差异——`tests/stream_progress_ui_20261115.cjs` 针对 12-12 之前的单层 `<summary>` 结构，`tests/chat_feedback_notes_ui.cjs:55` 仍断言 12-06 `visual-system.css` 改色前的旧 RGB 值 `rgb(25, 55, 46)`（现为 `rgb(24, 53, 46)`），均未归入本次通过计数。

---

## 三、受管发布与公网核验

- **19 个生产数据库在线备份与校验**：`d:\green-agent\data-prod\.maintenance-backups\pre-codex-ui-20261217-225720`（19/19 `PRAGMA quick_check == ok`，切换前 `stream_runs` 活跃/排队数为 `0`）。
- **冻结候选核验**：`20261217-225720-1e34cf` 共 617 文件，**612 个非目标文件 SHA256 与基线 `20261217-085819-41b931` 逐一完全一致**，`manifest_sha256 = af5edb7b3660e6ef6ce713f78230f48cee7334a81fd2c3a78603d35c72e3738f`；冻结包离线路由预检 `FROZEN_UI_CANDIDATE_PREFLIGHT_OK`。
- **线上验证回执**（`.dev-run/codex-stream-ui-20261217/live_verification_receipt.json`）：
  - `public_server.py status`：`release_id=20261217-225720-1e34cf`，`run_id=2f6e6df629334349a4d18234431ed381`，`status=running`，`supervisor_alive=true`，`local_ready=true`，`public_url=https://greenagent.top`，`restarts={server:0, tunnel:0}`。
  - 本机 `127.0.0.1:8001` 与公网 `https://greenagent.top` 的 `/api/ready`、`/`、`/codex-ui.css?v=20261217.1`、`/codex-stream.js?v=20261217.1`、`/stream-client.js?v=20261217.1` 全部返回 `200`，公网与本机静态资源字节 SHA256 与冻结候选 100% 一致。
  - 保留 `greenagent.top` 命名隧道、DNS、8001 端口、`data-prod` 与其余未提交工作区文件不变。

---

## 四、限制与后续建议

- 本次流式加速依赖公网 `polling` 模式自适应缩短间隔（280ms）+ 前端 60fps 节拍队列平滑释放；由于 Cloudflare 隧道对 SSE 存在缓冲，如需真正零轮询开销的毫秒级推流，后续可评估 WebSocket 或关闭边缘响应缓冲配置。
- 本次浏览器验收使用合成夹具验证渲染与交互，尚未在真机 iOS Safari / 微信内置浏览器中做真实长对话触控实测。
