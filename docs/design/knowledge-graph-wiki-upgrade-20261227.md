# 权威绿色知识库调研与「知识库 + 本体图谱 + Wiki」协同升级方案（2026-12-27）

- **检索与核验日期**：2026-12-27
- **状态**：只读调研与方案设计（尚未改动生产知识库、检索权重、模型参数或论文）
- **遵循约束**：严格遵守 `docs/design/retrieval-evaluation-jev-learning-plan-2026-10-15.md`（不静默修改向量模型、重排权重或检索阈值；新增知识均带 `authority_tier`、`source_url`、`verified_at` 元数据）。

---

## 一、现状盘点（基线实证）

1. **文本向量知识库（`knowledge_base/curated_v2/`）**：现有 10 篇精选专题文档（电网因子、家电新国标、国补、6 城电价、交通因子、碳普惠、节能手册、饮食循环、水气光伏、行为科学）；但 `knowledge_base/sources.json` 仅登记 2 条来源（其中 `IPCC-AR6` 抓取报错），缺乏国内官方排放因子库、CPCD 与国际开放基准库接入。
2. **企业级本体知识图谱（`src/knowledge/enterprise_ontology.py` v2.0.0）**：已覆盖 31 省 2023 电网因子（MEE/NBS 公告〔2025〕47 号），但存在 3 处缺口：
   - 居民阶梯/峰谷电价仅覆盖 6 省市（北/上/广/苏/浙/川），缺天津、重庆、武汉、西安、济南/青岛、长沙、合肥、厦门、郑州等主要城市；
   - 天气安全硬守卫仅收录 5 类（大雨/暴雨/雷暴/冰雪/高温），漏掉 Wave 12 已上线的 `严寒(≤0°C)` 与 `大风(≥38km/h)`；
   - 缺少 CPCD 个人生活消费品（饮食/快递/服饰/电子）与建筑供暖（集中供暖 vs 空调制热 vs 热泵）本体三元组。
3. **Wiki 层（`src/user_profile/wiki_*` + `src/knowledge/obsidian_sync.py`）**：目前仅维护用户个人画像 Wiki，未将用户所在城市的电网因子、阶梯电价、水价与碳普惠政策编织为本地化知识 Wiki 页（`local.green_context`），导致跨轮重复检索且缺乏带官方直链的统一证据卡。

---

## 二、2025–2026 全球与中国权威开放绿色知识库清单（零付费可接入）

| 层级 | 权威来源名称 | 发布机构 | 覆盖内容与最新版本 | 官方入口 / 开放格式 | 推荐落库位置 |
|---|---|---|---|---|---|
| **Tier A（中国国家级官方）** | **国家温室气体排放因子数据库（第二版）** | 生态环境部 + 国家统计局 + 国家气候战略中心 | 2026年3月发布第二版，共 **576 个**官方因子（267 个本土化实测 + 变异系数 + 重点产品碳强度 + 电力三口径） | `https://data.ncsc.org.cn/factories/index`（在线查询/公告表） | Neo4j 本体图谱 + `curated_v2` 锚点 |
| **Tier A（中国强制国标）** | **国家标准全文公开系统（家电能效）** | 市场监管总局 / 国家标委 | `GB 21455-2019`（空调）、`GB 12021.2-2025`（冰箱新国标，2026-06-01 实施）、`GB 21519`（电热水器）、`GB 20665`（燃气热水器）、`GB 29541`（空气能热泵） | `https://openstd.samr.gov.cn/` / `cx.sac.gov.cn` | `curated_v2` + 本体设备效率规则 |
| **Tier A（中国发改价格）** | **国家发改委 + 各地发改委居民价改公告** | 国家发改委 / 住建部 / 省市发改委 | 居民阶梯电价/峰谷分时电价、城镇居民阶梯水价（发改价格〔2011〕2617 / 〔2013〕2523 / 〔2013〕2676 号及各省市细则） | `https://www.ndrc.gov.cn/` 及省市发改委官网 | Neo4j 本体图谱（扩充至 15+ 重点城市） |
| **Tier A- / B（中国公益开源 LCA）** | **CPCD 2.0 / CPCD.2026 中国产品全生命周期温室气体排放系数库** | 生态环境部环境规划院 + 中国城市温室气体工作组（CCG） | 符合 ISO 14067 & 联合国 CPC 分类，数千条中国本土食品、服饰、家电、交通服务、能源与废弃物全生命周期碳足迹系数 | `https://lca.cityghg.com/`（公益开放） | `curated_v2`（生活消费碳足迹）+ 本体 |
| **Tier A（国际权威开放）** | **UK DESNZ / DEFRA GHG Conversion Factors（2024/2025）** | 英国能源安全与净零部（DESNZ） | 国际公认最细分交通（高铁/地铁/公交/航空/EV/燃油车 `kgCO₂e/pkm`）、酒店、餐饮、废弃物转换因子 | `gov.uk`（开放 XLSX，可转 CSV/JSON） | 国际对照参考（标注 UK 口径边界） |
| **Tier A（国际权威基准）** | **IPCC EFDB & US EPA GHG Emission Factors Hub** | IPCC TFI / 美国环保署 EPA | 全球温室气体清单基准方法学与对齐 IPCC AR6 GWP 的燃料/电力/交通排放因子 | `ipcc-nggip.iges.or.jp/EFDB` / `epa.gov`（XLSX） | 方法学口径边界与国际对照 |
| **Tier B（开源机器可读）** | **Our World in Data (`owid/co2-data`) & Climatiq OEFDB** | OWID (CC BY) / Climatiq Open | 全球各国能源结构、电力碳强度与活动排放转换因子，原生提供 CSV/JSON | GitHub 开源仓库（CC BY） | 离线宏观对比与可视化脚本 |

---

## 三、分模块升级方案（零额外 API 费用，待用户确认）

- **K1 — 知识库扩容与来源治理（`curated_v2` + `sources.json`）**：
  - 新增 4 篇 Tier A/B 高价值结构化 `curated_v2` 专题（每篇带完整 YAML Frontmatter `authority_tier`、`source_url`、`valid_from`、`storage_class`，确保前端 Perplexity `[1]` 引文悬浮卡精准显示 `现行有效` + 官方直链）：
    1. `ncsc_ghg_factor_db_v2_2026.md`（国家温室气体排放因子库第二版 576 因子与三口径适用边界）
    2. `cpcd_lifestyle_product_lca_china.md`（CPCD 中国居民日常饮食/快递/服饰/家电 LCA 碳足迹参考）
    3. `water_heating_winter_space_heating_china.md`（冬季取暖与热水器能效对比：`GB 21519/20665/29541` + 集中供暖 vs 空调 vs 热泵）
    4. `international_carbon_factors_boundary_guide.md`（IPCC EFDB / UK DESNZ / US EPA 国际口径与中国本土口径边界对照，防跨国因子混用幻觉）
  - 更新 `knowledge_base/sources.json` 注册表，纳入国家温室气体排放因子库、CPCD、国家发改委、OWID 等可核查来源。
- **K2 — 企业级本体图谱升级（`enterprise_ontology.py` v2.0 → v2.5 + Neo4j 投影）**：
  - 将 `RESIDENTIAL_TARIFFS_2025` 从 6 省市扩充至 **15 个核心城市**（新增天津、重庆、武汉、西安、济南、青岛、长沙、合肥、郑州），并补充城镇居民阶梯水价基准；
  - 补齐 `严寒(≤0°C)` 与 `大风(≥38km/h)` 天气安全硬守卫实体与关系，与 Wave 12 严寒禁骑代码完全一致；
  - 新增 CPCD 生活消费碳足迹三元组与取暖/热水器能效替代关系（`电热水器 → 空气能热泵`、`空调直热 vs 集中供暖`），同步刷新本地离线图谱与 Neo4j 投影。
- **K3 — Profile Wiki × 本地绿色知识 Wiki 融合（`src/user_profile/wiki_*`）**：
  - 新增自动合成页面 `local.green_context`（基于用户已确认城市，自动汇总该城市电网排放因子、阶梯/峰谷电价、碳普惠平台与适用家电国补，零额外 LLM 调用，全部来自确定性本体投影），使每次对话在 Wiki 召回阶段即可直接携带本地化权威参数与出处，同时在「我的资料」个人 Wiki 面板可视化展示。
- **K4 — 知识库检索质量隔离评测（不改模型/权重）**：
  - 在不改动任何向量模型、重排模型或排序权重的前提下，构建 20 题权威绿色知识评测集（覆盖 2026 因子库 v2、15 城电价、CPCD 饮食/商品碳足迹、严寒约束、国际口径防混用），输出扩容前后 Recall@5 / 证据来源命中率对照报告（`OFFLINE_SIM`），留痕作论文第 5 章实证。

---

## 四、验证与回退

- 所有新增文档均通过 `storage_router.py` 分类与去噪门禁、本体图谱单元测试与 20 题检索对照评测；不修改生产历史数据、不修改现有检索权重/阈值。
- 回退：通过受管发布镜像一键切回 Wave 20（`20261227-052832-9b5854`）。
