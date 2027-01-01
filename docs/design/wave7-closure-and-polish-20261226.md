# Wave 7 设计方案：双领域报告双向闭环、证据文案中文化与节能初版提速（2026-12-26）

## 1. 目标与实机依据

基于 Wave 6 Chrome 实机验证与 `data-prod` 遥测，本波次聚焦 3 项高价值收口：
1. **消除引用英文枚举漏出（`src/agent/core.py`）**：实机 QA 第 2 轮回答出现 `发改环资〔2025〕1745 号，verified_current`，源于 RAG 提示词与 `knowledge_refs` 直接注入原始 `evidence_status` 英文枚举。改为中文口径标签（`现行有效` / `历史口径` / `来源可查/时效待核` / `未核实`），同时保留结构化字段兼容。
2. **低碳出行 HTML 报告双向同源闭环（`src/agent/templates/travel_plan_report.html`）**：与 Wave 5/6r2 家庭节能报告对齐，在线托管出行报告点击遇阻芯片（`[data-b]`）时自动静默回传 `POST /api/behavior/barrier-rescue`（`behavior_key: 'low_carbon_travel'`），直写 `ScopedBeliefStore`；离线 `file://` 打开零网络请求，且严格通过 `audit_html_artifact`。
3. **家庭节能初版生成提速（`src/agent/energy/handler.py`）**：将 `reasoner.explain` 的 `max_tokens` 有界收紧至 `min(existing, 480)`（仅需 `selected_action_ids` JSON 与 2–3 句适配取舍说明），减少无效长文本生成耗时。

## 2. 改动范围（3 个受控发布目标文件）

- `src/agent/core.py`
- `src/agent/templates/travel_plan_report.html`
- `src/agent/energy/handler.py`

## 3. 验证与回退

- 隔离验证：`tests/test_wave7_polish_20261226.py` + `tests/test_central_loop_20261213.py` + `tests/test_wave1..6` + `tests/travel_map_ui.cjs` + `tests/expert_energy_report_1220.cjs`。
- 受管发布：`scripts/publish_wave7_1226.py`（基线 `20261226-115753-be6a3c`，支持一键 `rollback`）。
