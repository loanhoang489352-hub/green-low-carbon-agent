# Wave 9 实施与发布记录：通用纯事实 FAQ 共享缓存层（D6=A）与高德 SDK 预热（2026-12-27）

- **设计依据**：`docs/design/first-principles-human-factors-v2-plan-20261227.md`（Wave 9，用户拍板 D6=A）
- **发布版本**：`20261226-163018-50411b`（基线 `20261226-162538-5f8ed6`）
- **Manifest SHA256**：`0d6ae0b98a4918611609605fc11fd3920f40b9850cac95c240ef22afb0552f94`（686 files，3 targets，683 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（3 个受控发布目标文件）

1. **`src/agent/core.py`（决策 D6=A）**：为无个人代词、无画像依赖的通用绿色知识 FAQ（`demand.rule == 'green_knowledge'`）启用独立共享缓存层 `__shared_faq_v1__`（键含 `model` 与 `rag_digest`，受 `GREEN_AGENT_SHARED_FAQ_CACHE` 开关控制）；任何含个人情况的问题严格走每用户隔离缓存。
2. **`web/travel-map.js` + `web/index.html`**：暴露幂等 `window.prewarmTravelMap()`，用户发送出行类请求瞬间即异步预热高德地图配置与 JS SDK，消除 `done` 后 1–3s 白板地图等待。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- Python 回归：`wave9_and_core` 全绿（`8.37s`）；Playwright UI：`travel_map_ui` + `codex_stream_ui_20261217` 2/2 全绿。
