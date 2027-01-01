# Wave 11 实施与发布记录：低碳出行 1-Shot 批量选站画布与 Travel 账本闭环（2026-12-27）

- **设计依据**：`docs/design/wave11-travel-batch-confirm-20261227.md`
- **发布版本**：`20261227-023225-f61333`（基线 `20261226-163512-ac15f3`）
- **Manifest SHA256**：`14a68813a0b6c0d0b7b83b704d52746db6640da0d314be360d1f342f5f5fc0ce`（686 files，4 targets，682 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（4 个受控发布目标文件）

1. **`src/agent/travel/selection.py`**：新增 `selected_points_batch(task, action)` 与 `selection_demand` 对 `type == 'travel_place_batch'` 的严格校验支持（逐站复核高德提供商证据、GCJ-02 坐标、城市归属、`task_id`/`task_version` 与 1800s 时效，绝不信任客户端坐标）。
2. **`src/agent/travel/itinerary.py`**：支持 `patch.get('op') == 'select_poi_batch'`，一次性写入全部已核验站点并保留未受影响日提案。
3. **`src/agent/travel/handler.py`**：放行 `select_poi_batch`，并在行程所有站点确认完毕、产出已核验跨城到达方案时自动写入 `ExposureChoiceLedger`（`domain='travel', choice_status='chosen'`），打通此前 `0/23` 的 Travel 闭环以喂入 Wave 10B Travel Plackett-Luce 在线学习。
4. **`web/travel-map.js`**：当 `choosing && progress.remaining >= 2` 且存在 ≥2 个已核验待选站点时，在分站按钮上方展示 **`⚡ 一键采纳推荐全部 N 站`** 按钮（`.ga-batch-confirm-btn`），将 `c=e97485` 的 3 轮逐站往返压为 1 次点击，同时完整保留逐站微调能力。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- Python 回归：10 组全波次套件（Wave 1–11）全绿（`7.34s`）。
- Playwright UI 契约：`travel_map_ui.cjs` + `month_ui_20261219.cjs` 2/2 全绿。
