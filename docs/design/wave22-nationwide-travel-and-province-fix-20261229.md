# Wave 22 设计方案：全国绿色低碳出行省域消歧、自治州/县级旅游城市覆盖、死锁解除与跨省长途防护（2026-12-29）

## 1. 背景与生产取证依据

基于 `data-prod/stream_runs.db` 与 `.public-run/app-5871ac020d7f4d98ad70bd780961ca2f.log` 最新真实会话取证：

1. **P0-1 省级目的地死胡同（`sr_-Z-DHtGFF1a08Ws5n0v5Nt-_`「我要去云南两日游」）**：`request.py` 仅收录地级市与 4 个直辖市，未识别 27 个省/自治区，且未剥离自治州民族后缀（导致 `大理`、`西双版纳`、`迪庆`、`阿坝`、`伊犁`、`恩施` 等热门旅游自治州以及 `香格里拉`、`九寨沟`、`阳朔`、`敦煌` 等县级旅游城市全部无法归一化），把「云南」误判进 `scenic.py` 单点 POI 核验并报错 `名称尚未匹配`。
2. **P0-2 未解析目的地任务锁死（后续 3 轮）**：卡在 `destination="云南"` 后，用户发「第1天第1站改为：香格里拉」、「不需要推荐景点，只需要给我规划低碳出行」、甚至「当前规划存在问题，需要记录用户反馈」全部被锁死并原样重复报错。
3. **P1-3 超长跨省路线 `CommandUnavailable` + 28 小时自驾反超铁路（`sr_bmbvGaEcook_3ksSaZT0plnB`「我明天要去云南」）**：
   - 2,700km 跨省路线 `polyline` 超出 `commands.py` 的 `MAX_RESULT_BYTES`（512 KiB）触发 `CommandUnavailable`；
   - `scorer.py` 未对超长途单人自驾（`≥480 分钟` 或 `≥500 km`）施加疲劳驾驶与舒适惩罚，导致 `自驾 1712 分钟 / 641.97 kg` 反超直达铁路 `Z153`。

## 2. 改动范围（共 5 个受管生产文件）

1. `src/agent/travel/request.py`
   - 完善 `_city_names()`：自动剥离自治州/地区/盟及民族前缀后缀（解锁全国全部自治州：`大理`、`西双版纳`、`迪庆`、`阿坝`、`甘孜`、`伊犁`、`恩施`、`延边`、`湘西` 等），并补充高频县级旅游城市标准映射（`香格里拉 → 迪庆`、`九寨沟 → 阿坝`、`腾冲 → 保山`、`阳朔 → 桂林`、`敦煌 → 酒泉`、`婺源 → 上饶`、`凤凰 → 湘西`、`平遥 → 晋中`、`康定 → 甘孜`、`乌镇 → 嘉兴`）。
   - 新增 `lookup_province(value)`：基于 `config/regions-cn.json` 覆盖全国 27 个省/自治区，返回省名与热门低碳旅游城市候选列表（如云南→昆明/大理/丽江/香格里拉/西双版纳）。
2. `src/agent/travel/scenic.py`
   - 在 `resolve_destination` 与 `render` 中识别 `lookup_province(requested)`：遇省级目的地时零浪费跳过单点 POI 查询，返回清晰的省域选城指引与热门旅游城市建议。
3. `src/agent/travel/handler.py`
   - 当 `work.scenic` 命中省级目的地时，提供省内热门城市快捷按钮（如 `昆明2日游`、`大理2日游`、`丽江2日游`、`香格里拉2日游`）。
   - 解除未解析目的地锁死：当用户在新一轮输入具体城市（如 `第1天第1站改为：香格里拉`）时自动将原省名替换为对应城市并退出 `scenic` 死锁；当用户要求记录反馈或转为点对点交通时给出清晰解绑引导而不死循环。
4. `src/agent/decision/scorer.py`
   - 为超长途单人自驾（`duration_min >= 480` 或 `distance_km >= 500`）增加疲劳驾驶安全/舒适降权（`w_pen += 0.70`），避免 28 小时 `642 kg` 自驾反超城际铁路。
5. `src/agent/commands.py`
   - 在 `_stable_command_payload()` 中增加超限安全压缩：当序列化字节超 `MAX_RESULT_BYTES` 时，无损裁剪 `tool_result['routes']` 中超大 `polyline` 字符串（保留起终点坐标、里程、耗时、费用、碳排与文字步骤），彻底消除跨省长途路线 `CommandUnavailable`。

## 3. 验证与回退

- **自动化验证**：新增 `tests/test_wave22_nationwide_travel_20261229.py`（覆盖全国 27 省识别、自治州与县级旅游城市归一化、云南两日游省域引导、香格里拉解绑、28 小时自驾不反超铁路、超大 polyline 命令快照不崩 `CommandUnavailable`），并回归既有 travel 测试。
- **线上核验**：受管发布并核验 20/20 本地与公网探针（`restarts={server:0,tunnel:0}`）。
- **回退方案**：保留 Wave 21r2（`20261227-090050-1fc3fa`）完整镜像与 26 库热备。

## Wave 22r3 P2 收口补充（2026-12-30，基于 `20261229-202537-63293b`）
- **问题证据**：实机 Chrome 验收 `sr_UpHAia7IpYS2ehfXKBDa5yQi`（`我要去云南两日游`）显示 `suggestions: []` 且右侧弹出空画布含 `待补充：verified_places`。
- **方案（3 文件）**：
  1. `src/agent/travel/handler.py`：在 `work.scenic` 提前返回分支补齐 `province_disambiguation` 的 `suggestions`（`['昆明2日游', '大理2日游', '丽江2日游', '香格里拉2日游']`）。
  2. `web/index.html`：`hasItinerary` 排除 `destination_status === 'province_disambiguation'`，避免省份未定轮弹出空右侧画布。
  3. `web/travel-map.js`：`missingLabels` 补充 `verified_places: '具体城市与景点'`，消除英文内部字段漏出。
- **验证与回退**：隔离单测新增 `finalize()` 省份消歧 `suggestions` 断言 + 20/20 探针 + 真实 Chrome 复测；保留 `20261229-202537-63293b` 完整镜像与热备可随时回退。
