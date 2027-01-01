# Wave 12 设计方案：严寒/极端天气骑行适宜度判定、防缺失费用反超与排除词净化（2026-12-27）

## 1. 真实生产事故依据（`sr_A--ifQD`, `2026-12-27 10:42:49`）

拉取最新真实生产会话 `sr_A--ifQD`（北京实时天气 `晴 -5.7°C`，风速 `3.8 km/h`，路线约 `14.4–18.2 km`）暴露 3 项 P0 缺陷：
1. **气温/风速盲区**：`plan_check.py:_bad_weather` 与 `scorer.py` 仅检查雨雪雷暴天气码/关键词，未判断严寒低温（`temp_c <= 0°C`）、高温（`>= 36°C`）及大风（`>= 38 km/h`），导致 `-5.7°C` 显示「`骑行适宜度 未知`」且 `14.4 km / 57.4 分钟` 骑行仍标记 `recommendation_eligible=True`。
2. **缺失费用 `0.50` 导致高碳自驾反超低碳地铁**：`scorer.py:536` 对缺失 `cost_yuan=None` 的「自驾」给予 `0.50` 高分，而对已核实 `¥5.0`（且为唯一已知费用）的「公交+地铁」算出 `1.0 - 5/5 = 0.0` 分，导致低碳智能体在 `-5.7°C` 下以「契合当前天气」推荐 **`4.02 kg` 自驾** 而压低 **`0.36 kg`（低 11 倍碳排）的室内恒温公交+地铁**！
3. **内部标识漏出**：`route_handler.py:554` 将 `ScopedBeliefStore` 中来自报告遇阻点击的 `travel_mode_choice` 原样输出为「`已按你的要求排除：travel_mode_choice。`」。

## 2. 改动范围（3 个受控发布目标文件）

1. **`src/agent/travel/plan_check.py`**：
   - 新增统一天气适宜度判定 `evaluate_cycling_weather(weather, distance_km=None)`：`temp_c <= 0°C`（严寒）、`temp_c >= 36°C`（高温）、`wind_kmh >= 38`（大风）、降水/雷暴天气码、或 `0 < temp_c <= 5°C` 且骑行 `> 5 km` 均判定 `cycling_ok=False` 并给出明确中文原因；`_bad_weather` 复用该函数。
2. **`src/agent/travel/route_handler.py`**：
   - 渲染天气行时调用 `evaluate_cycling_weather(weather)`，有实时温度时绝不显示「`骑行适宜度 未知`」，而是准确呈现如「`⚠️ 不建议（严寒 -5.7°C，建议优先地铁/公交等室内交通）`」。
   - `已按你的要求排除` 仅展示真实交通方式（`_cn_map` 白名单），过滤 `travel_mode_choice` 等内部标识。
3. **`src/agent/decision/scorer.py`**：
   - 接入 `evaluate_cycling_weather`（严寒/高温/大风/雨雪均惩罚露天骑行与步行）。
   - 修复 `cost_score` 漏洞：缺失 `cost_yuan=None` 使用 `UNVERIFIED_NEUTRAL_PRIOR (0.20)` 而非 `0.50`，已核实费用映射至 `[0.25, 1.0]`（单已知费用 `0.75`），确保真实 `¥5` 公交/地铁绝不被未报价自驾反超；`dur_score` 映射至 `[0.15, 1.0]` 避免极端零分畸变。

## 3. 验证与回退

- 隔离验证：`tests/test_wave12_weather_and_scoring_20261227.py`（直接复现 `sr_A--ifQD` `-5.7°C` 场景）+ 全波次 Wave 1–11 回归 + `tests/test_travel_harness*`。
- 受管发布：`scripts/publish_wave12_1227.py`（基线 `20261227-023225-f61333`，保留 25 库热备，支持一键 `rollback`）。
