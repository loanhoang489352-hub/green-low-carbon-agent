# Green Agent 产品能力清单与开发建议

2027-01-02 核对受管版 `20270101-174457-f83768`。范围是项目自带能力，排除个人上传、开发助手插件和测试服务。查阅[设计](../design/capability-expansion-20270101.md)、[上次实测与操作指南](capability-expansion-20270101.md)、[原子技能拆分方案](../design/pack-editable-atomic-skills-20270101.md)。本轮只读盘点产品，新增文档索引，无程序变更、发布或外部业务查询。

## 运行时注册的 10 个 Skill

| 用途 | 运行时名称 | 主要工作 |
|---|---|---|
| 出行 | low_carbon_travel | 通勤、跨城与多日路线，比较时间、费用和碳排 |
| 节能 | energy_planning | 家庭电水气方案、约束筛选及行动复盘 |
| 政策 | policy_query | 查询政策与知识依据 |
| 画像 | profile_intake、profile_mining、profile_update | 分别负责采集、提取和更新 |
| 判断 | jev-decision | 需求判断与任务路由 |
| 饮食消费 | low_carbon_diet_consumption | 按食物组和有因子的商品比较替换方案 |
| 分时调度 | ev_and_smart_home_scheduler | 结合电价、功率和可用时间安排充电及家电，不控制设备 |
| 家庭预算 | household_energy_budget | 汇总匿名成员的分日增量、缺报与超支，目前离线协作 |

线上 `skills/*/SKILL.md` 有 13 份，含上述 9 项的说明包、碳核算 carbon-accounting、行为辅导 daily-behavior-coaching、记忆延续 memory-continuity 和开发参考 typesafe-ai。Jev 通过插件注册。说明包、路由策略和运行时注册存在交集，不能相加。

当前发布版 `packs/*/pack.json` 包含出行 7 步、家庭节能 6 步、政策与碳普惠核查 4 步。工作区比受管版多 13 份独立原子技能说明，恰好对应出行与节能的 13 个步骤。工作区尚未找到政策包 4 个步骤各自的独立目录。包中引用的步骤数不等于独立可执行技能数。

## 21 个本地 Tool

| 类别 | 工具注册名 |
|---|---|
| 出行 | travel_planning |
| 家庭 | household_profile、energy_planner、action_tracker、bill_and_label_ocr、ev_and_smart_home_scheduler、household_energy_budget |
| 核算 | carbon_footprint_query、carbon_behavior_quantification、carbon_inclusive_ledger、diet_consumption_lca |
| 知识 | knowledge_retrieval、live_search |
| 记忆和长结果 | memory_search、memory_remember、read_offload |
| 报告与提示 | report_export、daily_eco_tip |
| 路由、工具发现和计算 | jev_route、discover_tools、sandbox_python_calc |

OCR 经登录后的家庭节能页上传，合成图片通过测试，未评估自然拍摄样本识别率。碳普惠仅核对输入与地区口径，未对接官方验真或签发。注册不保证每次对话都能调用，仍受意图、授权、账号及服务可用性限制。

## 通用 MCP 与私人连接器

| MCP 服务 | 工具短名 | 范围 |
|---|---|---|
| rail_server | rail_tickets | 社区 12306 直达车次和二等座报价，已实查，不购票 |
| amap | charging、traffic | 官方 MCP 查充电站，基础驾车服务查首条路线分段路况。无实时空桩数 |
| outdoor | outdoor_conditions | 美标 AQI 和 PM2.5 模型值已实查，和风预警待配凭据 |
| real_data_server | weather、carbon_calc、geocode、transit_route | 天气、碳排、地理编码与公交 |
| green_domain_server | tariff_calculator、subsidy_matcher、carbon_inclusive_estimator、ics_action_reminder、ontology_reasoner | 电价、补贴、碳普惠、日历文件与本体推理。按地区、适用年份和后端配置使用 |
| caldav（私人） | calendar_get、calendar_put | 单次事件读回、创建及更新。模拟响应已测，缺本人绑定和账号配置 |
| obsidian（私人） | obsidian_save | 仅新建笔记。临时库实写通过，待本人绑定 |

5 个通用服务共注册 13 个工具。后两项私人服务的 3 个动作独立鉴权，不在通用工具表中。GitHub 和 Notion 仅预留模板，mock 已关闭。服务实测依据为上次实施记录，本次未使用地图配额。

## 建议路线与验收条件

| 优先级 | 下一步 | 可验证结果 |
|---|---|---|
| P0 | 自动核对 Skill 权限表、路由和工具注册名 | 重点查 carbon_footprint 与 carbon_footprint_query、energy_action_tracker 与 action_tracker。用真实注册表测试自然语言到工具调用，确认别名或修复绑定。当前仅证实名称差异，尚未证实用户请求失败 |
| P0 | 账单周期对齐与节能复盘工具，配套节能效果核验 Skill | 两期账单按天数、居住人数和天气条件比较。分开展示电量、价格影响及基线不确定性，缺可比数据时不归因 |
| P0 | 跨城门到门联程比较 Skill | 同时核对到站接驳、换乘余量、票价、目的地末班车和全程排放，缺失段单列，排除赶不上的方案 |
| P1 | 打通和风、CalDAV、Obsidian，再开发智能电表或 Home Assistant 只读 MCP | 专属账号隔离、授权可撤销、重复导入去重，测量数据与打卡分列 |
| P1 | 地区电价、补贴和碳因子版本工具，配合政策核查的 4 个独立步骤 | 返回适用地、生效日期、原文与版本，过期政策不得算作当前可享优惠 |
| P2 | 跨账号家庭预算、地方凭证导入与充电桩可用性查询 | 成员授权与退出、凭证防重复，明确区分平台验真和本地核算。空桩状态须有运营商来源与时间戳 |

## 核对方法

读取 `.public-run/release.json`、对应发布目录及本次启动实例的注册行。对照 [插件](../../plugins/)、[路由规则](../../src/agent/skill_router.py)、[通用 MCP](../../config/mcp_servers.yaml)、[私人 MCP](../../config/mcp_private.yaml)。用 `Get-ChildItem` 对比工作区及受管版 skills 和 packs，以 Python 解析 pack.json 的 skills 数组并将下划线换成短横线核对目录。启动汇总为 21 tools、10 skills，MCP 另注册 13 项。未读取个人上传或执行新的业务测试。以上优先级为建议，尚未立项。
