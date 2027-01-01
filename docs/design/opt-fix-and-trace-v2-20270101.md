# 五项实测缺陷修复与执行轨迹 Harness/Loop/RSI 升级设计方案（2027-01-01）

## 1. 目标与改造范围
1. **HTML 出行报告消空白**：将 `src/agent/templates/travel_plan_report.html` 的 2 列 CSS Grid 改为左右独立纵向列容器（`.report-col-main` 承接 `#arrival` + `#compare`，`.report-col-side` 承接 `#actions`），窄屏自动单列，彻底消除跨行高度差造成的巨大空白。
2. **中 / 英双语真实切换**：补齐 `web/i18n-v2.js`（挂接 `#lang-switcher` 与 `localStorage.green_agent_locale`），切换 `zh-CN` / `en-US` 时即时翻译全站导航、按钮、欢迎页 3 列卡片、Composer、技能市场与状态文案；通过 `stream-client.js` -> `POST /api/runs` -> `stream_runs.py` -> `core.py` 透传 `language` / `locale` 参数使后端按所选语言回复。
3. **统一「低碳出行规划」单一 Skill 入口 + 根治 `host_first_shadowed` 锁死**：
   - `src/skill_market/catalog.py` 将第一方 `low_carbon_travel`（内置）与 `low-carbon-travel`（仓库/已安装）在主目录合并为单一权威「低碳出行规划」卡片（保留内置回退能力于 `origins`）；
   - `src/skill_market/loader.py` 对已通过审核的第一方扩展覆盖同名内置引擎时放行并标注 `host_backed=True`、`effective_active=True`，启停与回退真实生效，非第一方三方包仍保留 `host_first_shadowed` 安全拦截。
4. **Composer 左下角 `N 项知识/画像` 真实交互浮层**：
   - 在 `web/chat-composer-v2.js` 新增独立可勾选浮层 `#composer-ctx-drawer`（含用户画像分域、绿色知识库/政策、近期记忆及 `@` 引用项），勾选状态即时更新按钮计数并通过 `context_sources` 透传给后端，支持 `Esc` 与点击外部关闭。
5. **结构化执行轨迹（Pack → Step → 市场 Skill 徽章 → Harness / Loop / RSI）**：
   - 新增 `src/agent/execution_trace_v2.py`，在 `stream_runs.py` 输出 `structured_trace`（含 `pack_id`、`pack_name`、分步 `steps[]`、市场可点击 `skills[]`、门禁 `harness_checks[]`、自愈 `loop`、经验沉淀 `rsi` 并对接 `ExperienceStore`）；
   - 前端升级渲染为层级化可折叠轨迹卡片，点击 Skill 徽章直达技能市场详情弹窗。
6. **能力缺口盘点**：产出 `docs/operations/capability-gap-audit-20270101.md`。

## 2. 验证与回退
- 本地隔离验证：复跑全量 Python 回归（455+ 既有 + 本轮新增 `tests/test_opt_fixes_20270101.py`，0 failed）与 4 视口 Playwright E2E（`tests/opt_verify_20270101.cjs`，截图保存至 `.dev-run/opt-verify-20270101/`）。
- 本轮仅本地验收，不执行线上发布或 `git push`；基线已锁定于 commit `16a44f1` 与受管版 `20270101-143804-4a037b`。
