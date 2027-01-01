# Wave 5 实施与发布记录：双向 HTML 报告闭环与实测边界加固（2026-12-26）

- **设计依据**：`docs/design/first-principles-100x-agent-plan-20261226.md` + Wave 1/4 实测回传缺陷收口
- **发布版本**：`20261226-113209-6c70ce`（基线 `20261226-111448-40054b`）
- **Manifest SHA256**：`049894bc5ec66edb47e09d92295a04caa52017721bdc5cfcb0c6edbbb9952737`（686 files，4 targets，682 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（4 个受控发布目标文件）

1. **`src/agent/templates/energy_plan_report.html` + `src/server/routers/reports.py`**：
   - 在线托管的 `/api/reports/...` 响应体与响应头同步将 CSP 放开为 `connect-src 'self'`（离线下载 HTML 文件仍保持 `connect-src 'none'` 且通过 `audit_html_artifact` 离线沙箱门禁）。
   - 家庭节能 HTML 报告内勾选行动（`markComplete`）或点击遇阻按钮（`[data-eb]`）时，在同源 `http(s):` 已登录态下自动静默回传 `POST /api/behavior/checkin` 与 `POST /api/behavior/barrier-rescue`，直写 `ScopedBeliefStore` 并驱动 Wave 3 Level 3 `compute_adaptive_difficulty`；离线 `file://` 打开零网络请求。
2. **`src/agent/decision/scorer.py`**：
   - 修复 Wave 4 基准暴露的单核实路线边界：`score_travel_routes` 将已核实碳排路线映射至 `[0.25, 1.0]`（单核实路线为 `0.75`），与 `score_energy_actions` 严格对齐，确保任何已核实碳排路线均高于 `UNVERIFIED_NEUTRAL_PRIOR (0.20)`。
3. **`web/utility-mixer.js`**：
   - 将 `/api/live-state` 空闲轮询间隔由 `6000ms` 调整为 `20000ms`（降低 70% 后台空闲 HTTP 负载，保留 `focus`/`visibilitychange`/`BroadcastChannel` 即时刷新）。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- Python 回归：44/44 passed（含 `test_wave5_closure_20261226.py`、`test_wave3_rsi_20261226.py`、`test_wave2_a2ui_20261226.py`、`test_wave1_100x_20261226.py`、`test_energy_planner.py`）。
- Playwright UI 契约套件：3/3 passed（`expert_energy_report_1220`、`staged_ux_studio_ui_20261218`、`month_ui_20261219`）。
