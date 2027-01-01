# Wave 12 实施与发布记录：严寒/极端天气骑行门禁、防缺失费用反超与排除词净化（2026-12-27）

- **设计依据**：`docs/design/wave12-weather-cycling-and-transit-scoring-20261227.md`（源于真实生产会话 `sr_A--ifQD`）
- **发布版本**：`20261227-024849-285702`（基线 `20261227-023225-f61333`）
- **Manifest SHA256**：`9f39ec39920e4421e5b35e6cd3af0f8174ac725e3a2464ecbf201ede7ec0e6f4`（686 files，3 targets，683 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（3 个受控发布目标文件）

1. **`src/agent/travel/plan_check.py`**：新增 `evaluate_cycling_weather(weather, distance_km=None)`，将严寒（`≤0°C`）、偏冷（`≤5°C` 尤其长途 `>5km`）、高温（`≥36°C`）、大风（`≥38 km/h`）及雨雪雷暴全部纳入确定性骑行/步行适宜度守卫，`_bad_weather` 统一复用。
2. **`src/agent/travel/route_handler.py`**：天气展示接入 `evaluate_cycling_weather`，`-5.7°C` 明确展示「`骑行适宜度 ⚠️ 不建议（严寒低温（-5.7°C），不建议骑行，优先地铁/公交等室内交通）`」而不再显示「未知」；「已按你的要求排除」按交通方式白名单过滤，彻底消除 `travel_mode_choice` 内部标识漏出。
3. **`src/agent/decision/scorer.py`**：接入严寒/高温/大风天气惩罚（`w_pen=0.85`），并修复 `cost_yuan=None` 给予 `0.50` 反超实价 `¥5` 公交/地铁的漏洞（改为 `UNVERIFIED_NEUTRAL_PRIOR = 0.20`，已知费用映射至 `[0.25, 1.0]`，耗时映射至 `[0.15, 1.0]`）。在 `sr_A--ifQD` 实测场景复现中，室内恒温 **`公交+地铁（0.36 kg，¥5）` 稳定击败 `自驾（4.02 kg）`**，同时 `-5.7°C` 下 `14.4 km` 骑行被拦截。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- 16/16 回归测试全绿（`7.18s`，含 `sr_A--ifQD` `-5.7°C` 直接复现单测）。
