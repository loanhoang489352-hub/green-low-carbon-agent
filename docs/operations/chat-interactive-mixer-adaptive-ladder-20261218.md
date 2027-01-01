# 聊天内偏好调音台、打卡驱动能力阶梯与论文理论透视实施与上线记录（2026-12-18）

- **对应设计文档**：[docs/design/chat-interactive-mixer-adaptive-ladder-20261218.md](../design/chat-interactive-mixer-adaptive-ladder-20261218.md)
- **候选与热备回执**：`.dev-run/chat-mixer-theory-20261218/candidate_receipt.json`
- **公网核验回执**：`.dev-run/chat-mixer-theory-20261218/live_verification_receipt.json`
- **视觉实景截图**：`.dev-run/chat-mixer-theory-20261218/{chat-energy-theory-1280.png, chat-travel-theory-1280.png, chat-theory-mobile-390.png}`

## 1. 状态分层（设计 / 已实现 / 已验证 / 已部署）

| 能力项 | 设计 | 已实现 | 已验证 | 已部署 |
|---|---|---|---|---|
| 聊天内 `utility_v2` 实时重排调音台（节能 + 出行） | 完成 | `web/utility-mixer.js`（v2：后端权重对齐、5 预设胶囊、4 维连续滑块、首位变化高亮条、舒适软降权透明池徽章、保存偏好） | 12 项新单测 + 143 项核心回归 + 无头 Edge 1280/390 实景翻转验收 | 已上线 `20261218-085025-90d449` |
| 双域偏好权重持久化回写规划器 | 完成 | `src/user_profile/utility_prefs.py`、`src/server/routers/utility_prefs.py`、`scorer.py`、`energy/{planner,handler,presentation}.py`、`travel/{presentation,route_handler,skills/catalog}.py` | 归属隔离、归一校验、节能+出行排序翻转、匿名 401 核验 | 已上线 `20261218-085025-90d449` |
| 真实打卡驱动 Beta-Bernoulli 能力阶梯 + 一键打卡/6 障碍闭环 API | 完成 | `behavior_closure.py`（聚合 `energy_completions` + 只读 `BehaviorStore`）、`tracker.py`、`utility_prefs.py`（`POST /api/behavior/quick-checkin` & `POST /api/behavior/barrier-rescue`）、节能/出行四处全传 `user_id` | 连续打卡 `steady → stretch`、连续未完成 `steady → step_down`、`no_opportunity` 零失败、6 障碍全闭环、`GREEN_AGENT_ADAPTIVE_LADDER=0` 开关 | 已上线 `20261218-085025-90d449` |
| 论文创新与六大理论实时透视引擎 | 完成 | `web/theory-showcase.js`（四元信念账本 + TTM 五阶段步进条 + TPB/ELM/SHIFT 标签 + Beta-Bernoulli 仪表与一键打卡 + 6 障碍救援 + Harness 门禁与完整 HTML 报告入口）、`web/codex-stream.js`、`web/index.html`（覆盖实时流式、续写与刷新接续）、`travel_plan_report.html` & `energy_plan_report.html` 同步后验条 | 无头 Edge 3 套套件全过（0 控制台错误、0 横向溢出）+ 3 张实景截图人工核验 | 已上线 `20261218-085025-90d449` |

## 2. 实际变更清单（受管发布 22 项运行时目标文件）

1. **新增（4 项）**：
   - `src/user_profile/utility_prefs.py`
   - `src/server/routers/utility_prefs.py`
   - `web/utility-mixer.js`
   - `web/theory-showcase.js`
2. **修改（18 项）**：
   - `src/server/routers/__init__.py`、`src/server/routers/system.py`（注册 `/utility-mixer.js` 与 `/theory-showcase.js` 静态白名单，避免线上 404）
   - `src/agent/decision/scorer.py`、`src/agent/behavior_closure.py`
   - `src/agent/energy/{tracker.py, planner.py, handler.py, presentation.py}`
   - `src/agent/travel/{presentation.py, route_handler.py, harness.py, skills/catalog.py}`
   - `src/agent/travel_reporter.py`、`src/agent/templates/travel_plan_report.html`
   - `src/agent/html_reporter.py`、`src/agent/templates/energy_plan_report.html`
   - `web/codex-stream.js`、`web/index.html`（移除不存在的 `travel-report.js` 引用，统一升级缓存版本至 `?v=20261218.1`）

**继续排除的工作区无关未提交改动**：`src/memory/short_term.py`、`src/agent/commands.py`、`knowledge_base/sources.json`、`knowledge_base/增量更新/update_log.json`。

## 3. 测试与浏览器视觉验收

| 类别 | 命令 | 结果 |
|---|---|---|
| 新能力与核心回归全套 | `.venv\Scripts\python.exe -m pytest -q tests\test_chat_mixer_ladder_20261218.py tests\test_enterprise_evolution_20261217.py tests\test_thesis_antigravity_upgrade_20261217.py tests\test_travel_multiskill_harness_20261217.py tests\test_energy_handler_loop12.py tests\test_route_handler_loop13.py tests\test_chat_experience_asset.py tests\test_skill_market.py` | **155 passed, 0 failed**（51.19s） |
| 静态路由补测 | `.venv\Scripts\python.exe -m pytest -q tests\test_chat_mixer_ladder_20261218.py tests\test_chat_experience_asset.py` | **21 passed, 0 failed**（1.80s） |
| 前端 JS 语法检查 | `node --check web\utility-mixer.js`, `web\theory-showcase.js`, `web\codex-stream.js` | **退出码 0** |
| 无头 Edge 聊天内调音台与理论透视 E2E | `node tests\chat_mixer_theory_ui_20261218.cjs` | **PASS**（`energyFlip: ac_filter_clean -> ac_temp_26`、`travelFlip: 骑行 -> 地铁`、`savedPosts: 1`、`checkinCount: 1`、`softPills: 2`、1280px & 390px 零溢出零报错；3 张实景截图人工核验通过） |
| 无头 Edge 报告/包与流式 UI 回归 | `node tests\enterprise_ui_reports_20261217.cjs` + `node tests\codex_stream_ui_20261217.cjs` | **全部 PASS** |

## 4. 受管发布与公网核验回执

- **基础版本**：`20261218-003244-f03c36`
- **当前线上版本**：**`20261218-085025-90d449`**（`run_id=a4ee35c55ad94b36bc3f6563e0eee762`）
- **文件完整性**：总文件 `653` 个 = `22` 目标文件 + `631` 非目标文件（逐一核验与 `20261218-003244-f03c36` SHA256 一致）；`manifest_sha256 = e6d023a9a0699081ea70ea5f4ea4420cf08bfce28f0accf0bec4c13d0a494661`
- **数据库热备**：`d:\green-agent\data-prod\.maintenance-backups\pre-mixer-theory-20261218-085025`（全部 **21 个生产 SQLite 数据库** `PRAGMA quick_check = ok`，切版前 `active_stream_runs = 0`）
- **线上巡检拦截实录**：首版候选 `20261218-084533-8b057a` 线上验证即发现 `system.py` 静态白名单遗漏导致 `/utility-mixer.js` 与 `/theory-showcase.js` 返回 `404`；立刻补入 `system.py` 并加单测守护，重冻发布 `20261218-085025-90d449` 后全量转绿
- **最终双端核验**（`live_verification_receipt.json`，`all_ok: true`）：
  - `public_server.py status`：`status=running`、`supervisor_alive=true`、`local_ready=true`、`mode=named_tunnel`、`public_url=https://greenagent.top`、`restarts={server:0, tunnel:0}`
  - `http://127.0.0.1:8001` 与 `https://greenagent.top` 均满足：`/api/ready` `200 ready=true`、`GET /` `200` 含全部 `?v=20261218.1` 引用且不含已废除的 `travel-report.js`
  - 6 项静态资源（`utility-mixer.js`、`theory-showcase.js`、`codex-stream.js`、`energy-report.js`、`skills.js`、`codex-ui.css`）与冻结包 **bit-for-bit SHA256 100% 匹配**
  - 5 项受保护接口匿名请求（`GET/POST /api/utility-weights`、`POST /api/behavior/quick-checkin`、`POST /api/behavior/barrier-rescue`、`GET /api/packs`）均返回 **`401`**

### 回退步骤
1. `.venv\Scripts\python.exe scripts\public_server.py stop`
2. `Copy-Item .dev-run\chat-mixer-theory-20261218\release.json.prev-20261218-003244-f03c36 .public-run\release.json -Force`
3. `.venv\Scripts\python.exe scripts\public_server.py run`（或设置环境变量 `GREEN_AGENT_ADAPTIVE_LADDER=0` 仅停用打卡接入）

## 5. 诚实局限与下一步

- 聊天内打卡与障碍救援属于用户自报行为证据与机制级实时演示，不等同长期自然人随机对照实验或表计实测净减排；
- 本轮未在公网使用真实账号消耗高德/模型配额做多轮实测；用户在浏览器打开 `https://greenagent.top` 登录后发送任意家庭节能或低碳出行请求即可直接体验。

## 6. 按钮热修补丁上线记录（2026-12-18 09:01）
- **根因**：`web/theory-showcase.js` 误找 `#user-input` / 首个隐藏 `<input>`，实际聊天输入框为 `#message-input`，导致「📄 生成完整交互式家庭节能报告」点击无响应。
- **修复与验证**：改为直接定位 `#message-input` 并调用 `win.sendMessage('生成完整家庭节能报告')`（含点击反馈态），`tests/chat_mixer_theory_ui_20261218.cjs` 新增按钮点击触发 `sendMessage` 断言并通过（12 项 Python + Edge E2E 全过）。
- **线上版本**：**`20261218-085902-b79423`**（`run_id=ed5ff9c6792d4faebb2a28386c28ab59`，2 目标叠加 / 651 非目标 SHA 不变，21 库热备 `pre-btn-hotfix-20261218-085902` 校验 ok，`manifest_sha256=f468c2222b9460f44a089fd3df17a33e60a6c7ae4614e0b0942f8e96933b5153`），本机与 `https://greenagent.top` 双端 `theory-showcase.js?v=20261218.2` SHA256 100% 匹配，监督器 `restarts={server:0, tunnel:0}`。
