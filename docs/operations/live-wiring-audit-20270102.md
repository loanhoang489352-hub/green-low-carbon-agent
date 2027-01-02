# 全站「未接入生效 / 断链 / 假按钮」系统性排查与修复清单（2027-01-02）

- **状态**：**已受管发布上线 `20270102-085700-7e2394`（`860` 文件，`manifest_sha256=a54bc4799286dd731e5cd953aa1a6a906669f3cee7513033704815c4d41e3a52`）并完成本机 8001 与公网 `https://greenagent.top` 48/48 只读探针全过（`all_ok=true`、`restarts={server:0,tunnel:0}`、`GET /api/models` 双端实测返回 `deepseek-chat`）**
- **生产库热备**：26/26 库通过 `PRAGMA quick_check`，目录 `D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270102-085700-7e2394`
- **独立常驻与回滚**：`Win32_Process` `run_id=c8977bebef934dab8338a4f0855085ba`；一键回滚 `python scripts/publish_live_wiring_20270102.py rollback`
- **核验截图**：`D:/green-agent/.dev-run/live-wiring-audit-20270102/`

---

## 排查与修复明细表

| 编号 | 问题现象 | 真实根因（文件与行号） | 修复方案与改动文件 |
|---|---|---|---|
| **#1（图 1 已报障）** | 「绿色资讯」→「问智能体解读」弹窗点「去对话提问」无效/不预填，且关闭按钮误显「返回市场」 | `web/skills.js:797-806` `preview()` 仅点击 `.tab[data-tab="chat"]` 未将 `sample` 填入 `#message-input`、`closeDetail()` 抢回焦点，且文案硬编码「返回市场」；`web/beta-features.js:423` 未传来源上下文；`web/index.html:4317` `switchTab` 未挂 `window` | 1) `web/skills.js`：`preview(promptText, opts)` 自动识别 `policy` 来源显示「返回资讯」，点「去对话提问」清空 `detailTrigger`、关闭弹窗、调用 `window.switchTab('chat')` 并用 `rAF` 将示例预填并聚焦 `#message-input`；<br>2) `web/beta-features.js` 透传 `{source:'policy', closeLabel:'返回资讯'}`；<br>3) `web/index.html` 暴露 `window.switchTab` 并透传 `opts` |
| **#2（图 2 已报障）** | 对话输入框底部始终显示「模型未上报」（登录/未登录态及新对话均如此） | `web/chat-composer-v2.js:782` 请求 `GET /api/models`，但 **`src/server/` 中根本不存在 `/api/models` 路由**（恒 404）；且 `resetReferences()`（第 871 行）每次点 `+ 新对话` 强制覆写回 `'模型未上报'` | 1) `src/server/routers/system.py` 新增公开只读 `GET /api/models`，直接读取真实后端 `get_llm_client()` / 环境变量配置的主模型名（不编造假名）；<br>2) `web/chat-composer-v2.js` `resetReferences()` 保留已拉取的 `state.modelName` |
| **#3（静态 404）** | `web/index.html` 加载 `/pack-tree.css` 与 `/pack-tree.js`，但两者不在 `system.py` 静态白名单中 | `src/server/routers/system.py:140-176` 与 `385-391` 遗漏 `/pack-tree.css`、`/pack-tree.js` | 在 `src/server/routers/system.py` `beta_asset` 字典与路由注册循环中补齐 `/pack-tree.css`、`/pack-tree.js`（全站 34 项静态资源 0 404） |
| **#4（出行 P0-1 未自动挂载）** | 真实对话返回的出行卡片未自动挂载 3 场景重排芯片与作用域切换 | `web/index.html:5985-6116` 渲染 `.travel-card` 时未写入 `data-duration-min`/`data-cost-cny`/`data-carbon-kg`，也未调用 `window.PMTheoryUX.attachTravelScenarioBar` | 在 `web/index.html` `.travel-route` 补齐 3 个数值 `data-*` 属性并在 `.travel-card` 挂载后自动调用 `window.PMTheoryUX?.attachTravelScenarioBar?.(travelCard, toolResult.routes \|\| [])` |
| **#5（P1-1/P1-2 首屏入口缺失）** | 「我的低碳成长」与「拍两期电费单」缺少主站始终可见可点击入口 | `web/pm-theory-ux.js` 原查找 `.empty-cards`/`#welcome-screen` 在 `index.html` 中不存在（实际为 `#welcome`），且顶部工具条未放置入口按钮 | 1) `web/index.html` `.chat-tools` 新增常驻按钮 `#growth-open-btn`（`🌱 低碳成长`）；<br>2) `web/pm-theory-ux.js` 改为挂载到 `#welcome` 内并在 `renderWelcomeCards()` 后可靠渲染 `#pm-life-entry-bar` |
