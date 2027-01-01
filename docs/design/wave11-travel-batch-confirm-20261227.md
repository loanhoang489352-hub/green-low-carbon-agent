# Wave 11 设计方案：低碳出行 1-Shot 批量选站画布与 Travel 账本闭环（2026-12-27）

## 1. 目标与真实会话依据

`data-prod` 最新真实会话 `c=e97485`（`2026-12-26 21:01–21:06`）暴露两大核心痛点：
1. **逐站往返高摩擦**：1 日游 3 站被迫发起 3 次独立 `travel_place` 请求（共 6 轮、墙钟耗时 4 分 08 秒），用户无法在满意推荐站点时一键全部确认。
2. **Travel `ExposureChoiceLedger` 闭环为 0**：`data-prod` 实测 `travel` 账本为 `0 chosen / 23 pending`，即便用户完成全部选站成单也未回写选择记录，导致 Wave 10B Travel 在线偏好学习缺乏闭环样本。

## 2. 改动范围（严格限定 4 个文件）

1. **`src/agent/travel/selection.py`**：
   - 新增 `selected_points_batch(task, action)` 与 `selection_demand` 对 `type == 'travel_place_batch'` 的支持；对批量中每一站复用同等严格的高德提供商证据、GCJ-02 坐标、城市匹配、`task_id`/`task_version` 与 1800s 时效守卫，绝不信任客户端坐标。
2. **`src/agent/travel/itinerary.py`**：
   - 支持 `patch.get('op') == 'select_poi_batch'`，一次性写入所有已核验确认站点并保留其余日候选与提案状态。
3. **`src/agent/travel/handler.py`**：
   - 放行 `last_change.get('op') in ('select_poi', 'select_poi_batch')`；当行程所有站点确认完毕并产出到达交通方案时，自动在 `ExposureChoiceLedger` 记录 `choice_status='chosen'`，彻底打通 Travel 闭环。
4. **`web/travel-map.js`**：
   - 当 `choosing && progress.remaining >= 2` 且待选站点均具备已核验候选 POI 时，在分站按钮上方展示 **`⚡ 一键采纳推荐全部 N 站`** 按钮，保留逐站微调能力的同时将 3 轮选站压为 1 次点击。

## 3. 验证与回退

- 隔离验证：`tests/test_wave11_travel_batch_20261227.py` + `tests/test_wave1..10` + `tests/travel_map_ui.cjs` + `tests/month_ui_20261219.cjs`。
- 受管发布：`scripts/publish_wave11_1227.py`（基线 `20261226-163512-ac15f3`，保留 25 库热备，支持一键 `rollback`）。
