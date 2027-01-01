# Wave 22 & 22r2 实施与上线验收记录：全国低碳出行省份消歧、自治州/县级市归一化与超长跨省路线修复（2026-12-29）

## 1. 背景与定位证据

- **设计文档**：[wave22-nationwide-travel-and-province-fix-20261229.md](../design/wave22-nationwide-travel-and-province-fix-20261229.md)
- **脱敏线上会话取证**（只读审查 `data-prod/stream_runs.db` 与 `.public-run/app-*.log`）：
  1. `sr_-Z-DHtGFF1a08Ws5n0v5Nt-_`（`"我要去云南两日游"`）：`云南` 为省级行政区而非地级市，被 `request.py` 路由至 `scenic.py` 单景点核验并因「名称尚未匹配」卡死，后续多轮补充 `香格里拉` 等仍被锁死。
  2. `sr_bmbvGaEcook_3ksSaZT0plnB`（`"我明天要去云南"`）：超长跨省路线（~2,700 km / 28.5 h）返回体因海量 `polyline` 超过 `MAX_RESULT_BYTES`（2 MiB）触发 `CommandUnavailable`；且 `scorer.py` 将 28.5 小时单人连续自驾评为 `w_score = 1.0`。

## 2. 实际改动范围

### Wave 22（`20261229-150556-77b4dd`，5 个受管目标文件）
1. `src/agent/travel/request.py`：
   - 新增 `_ADMIN_SUFFIX_RE`，剥离 `自治州/地区/盟` 及民族前缀后缀，使 `大理白族自治州 → 大理`、`西双版纳傣族自治州 → 西双版纳`、`迪庆藏族自治州 → 迪庆`、`阿坝`、`伊犁`、`恩施` 等全国自治州/地区全部正确归一化。
   - 新增 `_COUNTY_TOURIST_ALIASES`（`香格里拉 → 迪庆`、`九寨沟 → 阿坝`、`阳朔 → 桂林`、`敦煌 → 酒泉`、`凤凰 → 湘西`、`婺源 → 上饶`、`平遥 → 晋中` 等热门县级市/旅游区）。
   - 新增 `lookup_province(value)`，覆盖全国 27 个非直辖省/自治区及精选代表旅游城市列表。
2. `src/agent/travel/scenic.py`：
   - `resolve_destination` 与 `render` 检测 `lookup_province(name)`，返回 `status='province_disambiguation'` 及具体城市选项引导，不再将整省送入高德单景点查询。
3. `src/agent/travel/handler.py`：
   - `prepare()` 中当任务停留在 `work.scenic` 且用户在追问中给出具体城市（如 `第1天第1站改为：香格里拉` 或 `大理`）时，自动晋升为真实城市多日行程并退出 `scenic` 死锁。
   - `finalize()` 中对 `province_disambiguation` 状态生成城市快捷建议列表。
4. `src/agent/decision/scorer.py`：
   - 对超长单人自驾（`duration_min >= 480` 或 `distance_km >= 500`）增加疲劳安全舒适度惩罚（`w_pen += 0.70`），避免 28.5h 高碳自驾反超跨省铁路/公共交通。
5. `src/agent/commands.py`：
   - 在 `_stable_command_payload()` 中新增递归 `_trim_oversized_polylines(payload)`，仅当序列化字节数超过 `MAX_RESULT_BYTES`（2 MiB）时无损剔除冗余 `polyline` / `polylines` 坐标串，避免跨省长途路线抛出 `CommandUnavailable`。

### Wave 22r2 热修复（`20261229-154415-cf8d69`，1 个受管目标文件）
- 首次 Chrome 实机验收在 `我要去云南两日游` 路径捕获 `src/agent/travel/handler.py` 缺失 `re`、`normalize_city`、`TravelRequest` 导入导致的 `NameError`。
- 在 `src/agent/travel/handler.py` 顶层补齐导入，并在 `tests/test_wave22_nationwide_travel_20261229.py` 新增 `test_t1_itinerary_handler_prepare_province_and_city_promotion` 端到端单测覆盖该分支。

## 3. 隔离验证与上线结果

- **测试类型标注**：单元测试属 `OFFLINE_SIM`；20/20 探针与真实 Chrome 线上测试属 `REAL_SERVICE_TECH`（不推导真实自然人长期行为或实测减排）。
- **隔离单测**：
  - Wave 22：`wave22_unit` 17/17 通过（5.54s，含 Wave 16/17/22 与全生命周期回归）。
  - Wave 22r2：`wave22r2_unit` 18/18 通过（7.41s，含新增 `ItineraryHandler.prepare()` 省份与城市晋升测试）。
- **受管发布状态（已部署并验证）**：
  - 当前线上 Release：`20261229-154415-cf8d69`
  - `manifest_sha256`：`19e1f2441b9595787c6c6c5b04a894c6091220b72340f36b64f3ccd19c14be10`（690 文件；保留 26 库热备与回退基线 `20261229-150556-77b4dd` / `20261227-090050-1fc3fa`）
  - 本地与公网 20/20 探针（`http://127.0.0.1:8001` & `https://greenagent.top`）：`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`。
- **真实 Chrome Computer-Use 线上复测（`https://greenagent.top`）**：
  - `大理2日游`（Wave 22）：PASS — 正确归一化 `大理白族自治州 → 大理`，通过高德地图拉取真实景点 `大理古城（护国路172号）` 并展示在右侧低碳出行活画布，无 `CommandUnavailable`。
  - `我要去云南两日游` → `丽江2日游`（Wave 22r2）：PASS — 零 `NameError`/`INTERNAL`，清晰提示「云南」是省级行政区并给出昆明/大理/丽江/香格里拉/西双版纳选项；同会话回复 `丽江2日游` 立即退出省份消歧进入真实城市行程流程；**0 Console Errors / 0 Console Warnings / 0 4xx-5xx**。

## 4. 局限与后续待优化项（P2）

1. ~~**城市快捷芯片未渲染**~~ → **已在 Wave 22r3（`20261230-010151-ac26a7`，基于 `20261229-202537-63293b`）修复并实机验通**：在 `src/agent/travel/handler.py` 的 `work.scenic` 提前返回分支补齐 `suggestions`，真实 Chrome 复测 `我要去云南两日游` 底部成功渲染 `昆明2日游` / `大理2日游` / `丽江2日游` / `香格里拉2日游` 4 个快捷芯片，一键点击 `丽江2日游` 立即切入真实城市行程流程（0 Errors / 0 Warnings / 0 4xx-5xx）。
2. ~~**`verified_places` 英文内部字段漏出**~~ → **已在 Wave 22r3 修复并实机验通**：`web/travel-map.js` 中文化为 `待补充：具体城市与景点`（`manifest_sha256=7a4dce8564fba67d5fcb492beacea9c70c9e693136fd1a50b0650bfe40312ca9`，隔离单测 13/13 + 20/20 线上探针全过）。
3. **残余轻微观察**：省份消歧轮桌面宽屏右侧仍会展示空态提示画布（已无英文内部字段），不影响一键点击芯片切换城市。
4. 未改动检索排序权重、Jev 配置/阈值、碳排比较不变量与论文文件。
