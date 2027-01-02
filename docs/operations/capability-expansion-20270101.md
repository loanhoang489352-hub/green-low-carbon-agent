# 低碳能力扩展实施记录与使用说明

2027-01-01 至 01-02，北京时间。对应[设计与回退方案](../design/capability-expansion-20270101.md)和[能力盘点](capability-gap-audit-20270101.md)。宿主扩展面向 Green Agent 产品。未改用户个人 Codex 配置，未安装全局 npm 包。

## 使用入口

- 打开[家庭节能](https://greenagent.top/energy.html)，登录后在家庭画像中选取电费账单或能效标识照片。建议遮住姓名、住址、户号和二维码。浏览器先缩图，再由本站 Windows 中文 OCR 本机识别。核对或修改后才填入表单，另行选择是否保存。画像现有字段接收月电费、用户选择的峰谷习惯和家电种类。月电量、峰谷电量与占比、额定输入功率和等级可核对复制，不会被写入无对应字段的画像。识别失效保留手工填写。
- 聊天中可以问“帮我查高铁票，北京南站到南京南站，2027-01-04 的二等座”。按实际出发日替换日期。跨城首程要明确要求查票，例如“1 月 4 日从北京南站出发去南京一日游，查高铁车次与二等座”。仅查直达样本，不售票。行程匹配同一列车和站段时才用高德铁路里程估算，否则只列每百人公里的历史参考口径。
- 工具命令以当前端点支持的 JSON 为准。下列坐标是公开测试点。地图查询按服务账户有效额度执行，查询前需确认发送内容。充电站 POI 无实时空桩信息，实时分段路况只代表指定方向首条驾车路线前 50 段。空气质量为模型值。无预警数据时看当地气象台发布。
- 三个第一方技能直接注册到宿主，市场中显示为内置。可说“比较 200 克猪肉和等重鸡肉的饮食碳足迹”“电车和洗衣机怎么定时最省电”“帮我核对家庭能源预算”。下面的命令可以直接复算，不需要依赖模型拆参数。真实使用请替换演示价格、时间和数量。

```text
/tool mcp_rail_server_rail_tickets {"origin":"北京南站","destination":"南京南站","travel_date":"2027-01-04"}
/tool mcp_amap_charging {"longitude":116.3975,"latitude":39.9087}
/tool mcp_amap_traffic {"origin":"116.39130,39.90740","destination":"116.41850,39.90830"}
/tool mcp_outdoor_conditions {"longitude":116.4,"latitude":39.9}
/skill low_carbon_diet_consumption {"items":[{"name":"猪肉","quantity":200,"unit":"g"}],"alternatives":[{"name":"鸡肉","quantity":200,"unit":"g"}]}
/skill ev_and_smart_home_scheduler {"prices":[0.3,0.3,0.3,0.3,0.3,0.3,0.3,0.3,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9,0.9],"power_limit_kw":7,"green_hours":[1,2],"devices":[{"name":"电车","power_kw":7,"energy_kwh":14,"start":21,"end":7}]}
/tool carbon_inclusive_ledger {"region":"上海","activities":[{"id":"a1","kind":"shared_bike","confirmed":true,"quantity":10}],"receipts":[{"id":"r1","activity_id":"a1","grams":930,"points":930}]}
/skill household_energy_budget {"month":"2027-01","as_of":"2027-01-01","targets":{"electricity_kwh":100,"water_m3":10,"gas_m3":3},"checkins":[{"id":"d1","member":"甲","date":"2027-01-01","electricity_kwh":4},{"id":"d2","member":"乙","date":"2027-01-01","water_m3":0.3,"gas_m3":0.08}]}
```

## 配置和权限

| 项目 | 操作边界与可选配置 |
|---|---|
| 12306 | 本地已锁定社区 12306-mcp 0.3.11，Node ≥22.12。受管版运行预打包只读入口，校验 SHA256 9009138bf29aacaf565f98b078e691dbeb68cce14fd69ac8c40aa7b8b98b6d0e。开发构建从 scripts/rail_mcp 中的锁文件和 build.mjs 复现，第三方许可随包提供。 |
| 高德 | AMAP_MCP_KEY 可独立指定，未填复用项目 GAODE_API_KEY。官方 MCP 只允许 maps_around_search。路况用基础驾车规划 tmcs。无高级服务申请。 |
| 出行环境 | Open-Meteo / CAMS 模型提供美标 AQI 与 PM2.5。点对点天气查询复用现有位置并将附加查询坐标取至两位小数，复用 10 分钟缓存。单独查询需明确给出经纬度。和风天气需在本机服务环境设置 QWEATHER_API_HOST（仅项目专属子域名，结尾 .qweatherapi.com）与 QWEATHER_API_KEY。启用前确认有效预算与位置用途。 |
| 个人连接器 | config/mcp_private.yaml 隔离两项 stdio 服务，不加入通用模型工具表。设置 GREEN_PRIVATE_USER_ID 为本人在产品中的已验证 user_id，禁止使用游客标识。未绑定、未登录、委托只看不存或未确认时禁止写入。保留在受管服务私有环境中，重启时生效，不把值放进普通文档、代码或聊天。 |
| Obsidian | 本机 OBSIDIAN_VAULT_PATH 已有目录，网页需完成上述本人绑定。打开家庭画像下方“个人日历与笔记”，填写并核对标题和内容，仅新建 GreenAgent 子目录中的纯文本 Markdown。以随机文件名排除覆盖，不允许浏览宿主库。 |
| CalDAV | 另需 CALDAV_URL（HTTPS 日历集合完整路径）、CALDAV_USERNAME 和 CALDAV_PASSWORD（专用密码）。支持按自选编号写入单次提醒、读回修改后的标题和时间、按强 ETag 更新。遇到冲突须重新读取。不自动合并、不删除、不读无关日历、不以收到提醒推断用户完成行动。保留 ICS 下载。 |
| 家庭、碳普惠和调度 | 多人以匿名代号提交不重复的分日增量，当前为离线汇总，未设跨账号共享数据库。碳普惠工具只比对用户输入与适用口径，不登录地方账户、不验凭证真伪、不签发或兑现。充电与家电最多四项，按输入电价和功率余量搜索连续时窗，不控制设备。 |

## 核验依据和范围

资料核查于 2027-01-01 至 01-02。铁路使用[社区上游](https://github.com/Joooook/12306-mcp)和[铁路官方渠道](https://www.12306.cn/)。高德见[官方 MCP 接入](https://lbs.amap.com/api/mcp-server/gettingstarted)、[基础路径规划](https://lbs.amap.com/api/webservice/guide/api/direction)与[高级服务界限](https://lbs.amap.com/api/webservice/guide/api-advanced/traffic-situation-inquiry)。天气见[空气质量 API](https://open-meteo.com/en/docs/air-quality-api)、[美标 AQI 分级](https://www.airnow.gov/aqi/aqi-basics/)、[预警字段](https://dev.qweather.com/docs/api/warning/weather-alert/)。日历按 [RFC 4791](https://www.rfc-editor.org/rfc/rfc4791) 与 [RFC 5545](https://www.rfc-editor.org/rfc/rfc5545.html) 的单次事件子集实现。

饮食使用[中国食物生命周期数据库](https://doi.org/10.17632/37jnjbt454.4)与[表 1 食物组均值](https://doi.org/10.3389/fsufs.2025.1502264)，同组均值不能区分牛肉和猪肉，消费品限[厂商产品报告第 78 页](https://www.apple.com/environment/pdf/Apple_Environmental_Progress_Report_2026.pdf#page=78)指定机型，支持明确单位、边界与出处的用户因子。[碳普惠源表](../../src/agent/tools/carbon_inclusive_ledger.py)列出北京、上海、广东各口径链接。广东只作历史参考，北京缺另行发布的因子时留空。积分与排放量分列。未进行真实家庭行为或减排收益实验。

## 实施与实测

- 初始基线 20270101-143804-4a037b。工作中另一次发布生效，改用 b161566 对应 20270101-162319-524acd 作为冻结基线，避免覆盖已有工作。宿主工具和技能见 plugins/green_lifestyle.py。市场展示关联文档，未更改 quality.py、已签审摘要或原出行包。默认不启动 mock，补齐真实数据脚本。MCP 子进程缺宿主用户级 HTTP 依赖，改为标准库 HTTPS 和惰性导入。跨城首程铁路报价独立于行程排名和缓存。
- 公开样本实测，2027-01-01 23:31 北京时间，1 月 4 日北京南站至南京南站，G4125 04:50–08:46 二等座 463 元，G1001 06:15–10:37 二等座 400 元。当时的展示值随时变化，未购票，未验证全部车次。高德工具发现后按当次授权免费查询各一次，官方 MCP 返回 10 条充电站 POI，驾车基础服务有交通状态，适配器保留 50 条路段。未申请收费服务。2027-01-02 01:41 公开城市样本经 stdio 查询返回 PM2.5 210.9 μg/m³ 与美标 AQI 189，触发露天方式限制。和风凭据未配置，未抓取真实官方预警。
- 隔离数据和图像。Windows 中文 OCR 从合成图取得 9 项匹配读数。Edge 1440、1280、390、360 四档测试涵盖图片、确认、空识别、错误、登录失效、模拟日历与笔记。原始证据位于 .dev-run/bill-ocr/ 的 review-*、private-*。Obsidian 只在临时库实写，CalDAV 使用模拟响应验证创建、读回、冲突与更新。使用真实凭据的日历及知识库未测试。
- 在本机调用上文三个技能和碳普惠工具复算示例。电车选中 01:00–03:00，上海共享单车 10 公里按示例口径算得 931 克，输入凭证 930 克，相差 −1 克。均为合成输入，未向平台提交。

## 回归与限制

发布证据统一保存在本机 `.dev-run/capabilities-20270101/`。冻结副本执行前后核对清单逐文件 SHA，使用隔离数据目录。以下各轮有交集，不能将通过数累加为全库通过数。

| 范围 | 结果 |
|---|---|
| `python scripts/publish_capabilities_20270101.py checks` | 13 组 163 通过，0 失败，42.72 秒，含上述 4 个 Edge 视口。用例清单见[发布脚本](../../scripts/publish_capabilities_20270101.py)的 TESTS。7 个 stdio 服务离线发现，5 个通用服务注册，个人连接器与模拟服务不进入通用工具表。见 checks.json 和 20270101-174457-f83768-checks.log，日志 SHA256 `a67382baf64b3bbbebfecd74d7f593b188696b0f0607b0483d8a25b430d225fe`。 |
| 冻结副本附加回归 | 在 fixture-20270101-174457-f83768 中执行 `python -m pytest tests/test_skill_files_20261115.py tests/test_skill_standard_20261115.py tests/test_skill_market_quality_20261206.py -q --tb=short --basetemp=temp-extra`，46 项通过。 |
| 安全复核 | 在发布副本上用 `skill_market.safety.scan_package` 检查 3 个新增技能目录，均无发现。对 29 个宿主 Python 文件用 `scan_source` 检查，6 个涉及网络，另有 OCR 调用固定的本机 PowerShell 脚本。核查了服务范围、最小环境、图片经 stdin 输入、超时与并发限制。铁路子进程运行固定摘要的包。既有 files.py 的动态 getattr 调用使扫描器报错，该文件按基线逐字节核对，仅新增三行内置技能映射。 |

工作树扩大回归曾有失败，保留以下复现边界。

```powershell
$env:PYTHONPATH='src'
$env:PYTHONUTF8='1'
python -m pytest tests/test_bill_and_label_ocr.py tests/test_lifestyle_capabilities.py tests/test_rail_mcp_20270101.py tests/test_progressive_skills_20270101.py tests/test_skills_migration_orchestrator_20270101.py tests/test_real_mcp_config.py tests/test_mcp_registry.py tests/test_p6s16_mcp_integration.py tests/test_carbon_mcp_recommendations.py tests/test_travel_weather_safety.py tests/test_wave12_weather_and_scoring_20261227.py tests/test_travel_plan_check_20261130.py tests/test_codex_cognitive_engine_20261218.py tests/test_skill_standard_20261115.py tests/test_skill_market_quality_20261206.py tests/test_skill_files_20261115.py tests/test_mcp_streamable.py -q --tb=short
```

- 17 组首轮 199 通过、4 失败，见 first.log。旧 test_p6s16_mcp_integration.py 三项要求本机 8000 测试服务与 mock，实际未运行。新增 [test_capability_integration.py](../../tests/test_capability_integration.py) 在隔离进程验证真实注册和路由。未在 8001 启用测试服务。另一个用例要求同名 sandbox_python_calc 并发，现有守卫串行执行。以原 release 的 src 设置 PYTHONPATH 运行 `python -m pytest --noconftest tests/test_codex_cognitive_engine_20261218.py::test_mid_loop_dynamic_tool_unlock_and_parallel_execution -q --tb=short` 同样失败，保留守卫。
- `python -m pytest tests/test_bill_and_label_ocr.py tests/test_household_combination_loop32.py tests/test_weekly_action_reference_loop33.py -q --tb=short` 为 89 通过、4 失败。4 项均为 loop32 合并提示旧文案断言，在 16a44f1 的隔离基线复现。未改断言。
- 另一轮工作树回归排除上述 8000 和并发用例后，151 通过、1 失败。并行开发在 src/skill_market/files.py 加入通用回退，影响 test_builtin_only_exposes_actual_definition_file，初次发布预检也识别出文件漂移。保留该工作树改动，限定本次发布只合入三个显式映射，重新校验候选摘要和字节，冻结版通过上表 46 项。

## 受管发布与回退

2027-01-02 北京时间执行 `python scripts/publish_capabilities_20270101.py` 的 build、checks、preflight、apply、verify 子命令。版本号沿用受管系统 UTC 日期。改前文件备份在 original 和 `.dev-run/bill-ocr/energy-before.html`。以 724 文件的 `20270101-162319-524acd` 为基线，纳入 43 个目标文件，保留其余 707 个原文件。已上线 **20270101-174457-f83768**，750 文件，manifest SHA256 `b6666553e2dc4c6caed3697f51db085b4a75c86eccadd63603f965189e6b955b`。切换前热备 26 个 SQLite 库并检查完整性，备份在 `data-prod/.maintenance-backups/pre-memory-20270101-174457-f83768`。未改变命名隧道、DNS、8001 或生产数据目录。

运行实例 `b0fa931bf5484e37902e5e3b18adb36e` 的注册日志确认铁路、充电、路况、空气质量、OCR、饮食、调度、凭证与家庭预算均已加载。核验时无 Traceback。本机与 [公网](https://greenagent.top/api/ready) 合计 **38/38 通过**，服务与隧道重启数均为 0。核对了节能页内容、匿名 OCR 和私人同步请求返回 401、管理端 MCP 状态接口返回 404。证据见 published.json、capabilities-verification.json。未用真实用户账号在线提交照片或执行写入。

回退前核对当前指针仍为本次版本，再执行 `python scripts/publish_capabilities_20270101.py rollback` 切回 `20270101-162319-524acd` 并复核本机和公网就绪状态。保留 previous.json 与 candidate.json，不重新构建覆盖。未执行回退或恢复生产库。

后续仅在具备专属凭据、明确本人账号及授权范围后，验证和风实况预警、本人 CalDAV 单次提醒的读回与更新、指定 Obsidian 库新建笔记。真实票价、用户拍照识别率、实际减排量和平台认可度须分别验证。高德两次公开样本额度已用完，未重试。
