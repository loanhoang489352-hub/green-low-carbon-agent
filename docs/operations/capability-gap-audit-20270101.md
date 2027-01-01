# Green-Agent 真实能力盘点与缺口审计报告（Tools / MCP / Skills · 2027-01-01）

## 一、当前代码侧已注册真实能力盘点

### 1. 本地已注册 Tools（16 个）
| 分类 | 工具名 | 作用 |
|---|---|---|
| travel | `travel_planning` | 高德地理编码/路线规划/天气与交通碳排核算 |
| energy | `household_profile`, `energy_planner`, `action_tracker` | 家庭画像读写、电水气节能方案生成与行动打卡 |
| carbon | `carbon_footprint_query`, `carbon_behavior_quantification` | 碳足迹查询与减排行为量化 |
| knowledge | `knowledge_retrieval`, `live_search` | 三路融合本地知识库检索与联网检索 |
| memory | `memory_search`, `memory_remember`, `read_offload` | 跨会话语义记忆检索、显式记忆写入与长文卸载读取 |
| reasoning / meta | `jev_route`, `discover_tools`, `sandbox_python_calc` | Jev 决策原语路由、动态工具发现、受限 Python 核算 |
| report / eco | `report_export`, `daily_eco_tip` | 离线交互式 HTML 报告导出、每日环保提示 |

### 2. 已配置 MCP Servers（`config/mcp_servers.yaml`）
- **已启用（3 个 stdio）**：
  1. `mock_server`（`scripts/mcp_mock_server.py`）：测试用 echo/weather/carbon。
  2. `real_data_server`（`scripts/mcp_real_server.py`）：Open-Meteo 天气、碳排计算、高德地理编码与公交换乘。
  3. `green_domain_server`（`scripts/mcp_green_domain_server.py`）：阶梯峰谷电价测算、2025–2026 国补匹配、碳普惠折算、If-Then `.ics` 日历提醒、Neo4j 本体推理（共 5 个工具）。
- **已预置但默认关闭（3 个 Streamable HTTP）**：`mock_http_server`、`github`、`notion`。

### 3. 已盘点产品 Skills（10 个目录 + 2 个四层编排技能包）
- 产品原子技能：`low-carbon-travel`、`energy-planning`、`policy-query`、`carbon-accounting`、`daily-behavior-coaching`、`memory-continuity`、`profile-intake`、`profile-mining`、`profile-update`、`typesafe-ai`（开发者参考）。
- 四层编排技能包：`low-carbon-travel-pack`（多日低碳出行全流程）、`household-energy-pack`（家庭深度节能改造）。

---

## 二、高价值缺失能力缺口清单（供专家蜂群决策）

### A. 可直接安装 / 启用现成 MCP 或社区 Skill（低开发成本）
1. **高德官方 MCP（`amap-maps`）**：补齐步行/骑行/新能源充电桩 POI、实时路况与天气一体化查询，替代单点 REST 拼装。
2. **铁路 / 12306 时刻表与高铁余票 MCP**：补齐跨城低碳出行中「高铁车次、历时、二等座票价与碳排对比」的真实数据源（目前跨城首程缺乏实时车次表）。
3. **日历 / 提醒双向同步 MCP（CalDAV / Google Calendar / Apple Calendar）**：替代目前仅能手动下载 `.ics` 文件的弱闭环，实现 If-Then 行为提醒真实触达与打卡回流。
4. **空气质量（AQI）与极端天气预警 MCP**：补齐骑行/步行门禁在雾霾（PM2.5 > 150）与高温/台风预警下的健康安全守卫。
5. **Notion / Obsidian / 飞书文档 MCP**：将周度碳账单、家庭节能改造清单和行程单自动沉淀至用户个人知识库。

### B. 需自建领域 Tool / Skill（强业务壁垒与论文价值）
1. **电费账单 / 家电能效标签 OCR 解析 Tool（`bill_and_label_ocr`）**：用户拍照上传电费单或空调/冰箱能效标识，自动提取月度 kWh、峰谷占比与额定功率，替代手工问卷填写。
2. **智能家居 / 绿电与充电桩分时调度 Skill（`ev-and-smart-home-scheduler`）**：结合当地峰谷电价曲线与光伏/绿电时段，自动生成新能源车谷电充电与热水器/洗衣机定时策略。
3. **饮食与消费碳足迹量化 Skill（`low-carbon-diet-consumption`）**：目前饮食/消费领域仅有画像字段占位，缺乏基于中国食材/消费品 LCA 排放因子的量化替代工具。
4. **个人碳普惠账户与减排凭证对账 Tool（`carbon_inclusive_ledger`）**：对接北京绿色生活季、上海碳普惠、广东碳普惠等地方口径，将用户确认执行的地铁/骑行/节电行为换算为可核验积分与减排证明。
5. **多用户家庭协作与能源预算 Skill（`household-energy-budget`）**：支持家庭成员共享月度电水气预算目标、异常用电告警与共同打卡复盘。

---

## 三、代码侧与专家蜂群「已具备 / 缺口待现装 / 缺口待自建」逐项对账表

| 能力领域 | 当前状态 | 现有实现 / 建议动作 | 优先级 |
|---|---|---|---|
| 高德路线/地理编码/公交换乘 | **已具备** | `travel_planning` + `real_data_server`（可升级高德官方 MCP 补全充电桩/实时路况） | P1 |
| Open-Meteo 实时天气与骑行门禁 | **已具备** | `real_data_server` + `evaluate_cycling_weather` | 已落地 |
| 阶梯峰谷电价、国补、碳普惠估算、`.ics`、Neo4j 本体 | **已具备** | `green_domain_server`（5 个 MCP 工具）+ `energy_planner` | 已落地 |
| 本地知识库三路融合检索 & 联网搜索 | **已具备** | `knowledge_retrieval` + `live_search` | 已落地 |
| 跨会话记忆、画像分域、DeletionProof & ExperienceStore | **已具备** | `memory_search`/`memory_remember` + `deletion_proof.py` + `experience.py` | 已落地 |
| 铁路 / 12306 高铁车次与二等座票价/碳排对照 | **缺口待现装** | 建议接入铁路时刻表 MCP，补齐跨城首程实测车次 | **P0** |
| 空气质量（AQI/PM2.5）与极端天气预警 | **缺口待现装** | 建议接入 AQI/气象预警 MCP，纳入骑行/步行健康门禁 | **P1** |
| 日历双向同步（CalDAV / Google / Apple Calendar） | **缺口待现装** | 替代手动导入 `.ics`，形成 If-Then 提醒真实触达 | **P1** |
| Notion / Obsidian / 飞书知识库沉淀 | **缺口待现装** | 仓库已有 `notion` MCP 模板（默认关），补齐 OAuth 即可启用 | P2 |
| 电费账单 / 家电能效标签 OCR 解析（`bill_and_label_ocr`） | **缺口待自建** | 拍照自动提取月度 kWh、峰谷占比与功率，消除问卷阻力 | **P0** |
| 饮食与消费 LCA 碳足迹量化（`low-carbon-diet-consumption`） | **缺口待自建** | 基于中国食材/消费品排放因子实现量化替代建议 | **P1** |
| 新能源车谷电充电与智能家居分时调度 | **缺口待自建** | 结合峰谷电价曲线生成自动充电与家电定时策略 | P1 |
| 地方碳普惠减排凭证对账与家庭协作预算 | **缺口待自建** | 对接北京/上海/广东碳普惠口径与多成员月度预算告警 | P2 |

## 四、Harness / Loop / RSI 五条安全红线核对
1. 单 Stage 有界 Loop 上限 `<= 3`（当前默认 `max_loops=2`）且具备状态指纹环路熔断（`PackWorkflowEngine` + `UnifiedSkillOrchestrator`）。
2. 权限严格按 `Global ∩ Stage ∩ Skill ∩ Consent` 取交集，脚本开关任一层为 `false` 即硬拒。
3. RSI 仅做离线/候选沉淀（`online_hot_mutation=False`），严禁在线热修改生产 Prompt、Skill 或门禁阈值。
4. 瞬态 5xx / 超时 / 429 限流错误自动过滤，绝不沉淀为业务改写规则。
5. 所有外接 MCP 与自建 Tool 均受 `safety.py` 静态扫描与审核门禁约束。

