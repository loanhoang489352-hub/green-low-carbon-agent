# Wave 7 实施与发布记录：双领域报告双向闭环、证据中文化与节能初版提速（2026-12-26）

- **设计依据**：`docs/design/wave7-closure-and-polish-20261226.md`
- **发布版本**：`20261226-120537-cb0be7`（基线 `20261226-115753-be6a3c`）
- **Manifest SHA256**：`0a623054e20cbc51a8aba3f23e296ba52fa2c139d02c77b0005709b52b3e094e`（686 files，3 targets，683 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（3 个受控发布目标文件）

1. **`src/agent/core.py`**：将 RAG 提示词与 `knowledge_refs` 注入的 `evidence_status` 映射为中文口径标签（`verified_current` → `现行有效`、`verified_historical` → `历史口径`、`source_linked` → `来源可查/时效待核`、`unverified` → `未核实`），彻底消除英文枚举漏入中文回答。
2. **`src/agent/templates/travel_plan_report.html`**：在线托管出行 HTML 报告点击遇阻芯片（`[data-b]`）时，在同源 `http(s):` 已登录态下自动静默回传 `POST /api/behavior/barrier-rescue`（`behavior_key: 'low_carbon_travel'`），直写 `ScopedBeliefStore`；离线 `file://` 打开零网络请求且通过 `audit_html_artifact`。至此**家庭节能 + 低碳出行双领域 HTML 报告均已完成双向同源闭环**。
3. **`src/agent/energy/handler.py`**：为 `reasoner.explain` 增设 `max_tokens <= 480` 有界上限，减少初版说明无效长文本耗时。

## 2. 隔离验证结果与实机终验（`REAL_SERVICE_TECH`）

- Wave 7（`20261226-120537-cb0be7`）：8 组 Python 回归 + 2 套 Playwright UI 契约全绿；20/20 探针 `all_ok: true`；Chrome 实机验通证据级别全面中文化（`证据:现行有效` / `证据:未核实`，零 `verified_current` 漏出，0 JS 报错 / 0 警告 / 0 5xx，录屏 `recording_26.mp4`–`recording_28.mp4`）。
- Wave 7r2 单文件热修复（`20261226-121921-bc7489`，`manifest_sha256=ff81c8cd5fe93aa6fdabf600955cc828e7fe11123e697dfe5bd58db48446692a`）：补齐 `energy_plan_report.html` 在线打卡载荷 `consent: true` 与 `plan_id` 以满足 `/api/behavior/quick-checkin` 主动同意硬守卫；`wave5_and_wave7` + `expert_energy_report_1220.cjs` 全绿。
