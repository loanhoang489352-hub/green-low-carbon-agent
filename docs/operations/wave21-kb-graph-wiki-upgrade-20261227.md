# Wave 21 实施与上线核验记录：权威绿色知识库、本体图谱 v2.5 与本地绿色 Wiki 融合（2026-12-27）

- **任务对应设计文档**：`docs/design/knowledge-graph-wiki-upgrade-20261227.md`
- **K4 隔离对照评测报告**：`docs/research/kb-graph-wiki-eval-20261227.md` · `docs/research/kb-graph-wiki-eval-20261227.json`
- **状态**：已设计 / 已实现 / 已本地验证 / **已部署并经 20/20 线上核验通过**
- **当前线上 Release ID**：`20261227-090050-1fc3fa`（经 `Wave 21` `20261227-084339-862e02` 8 文件 + 生产向量库增量入库 `+10 chunks` + `Wave 21r2` `20261227-090050-1fc3fa` 1 文件 DSML 净化与无工具重试兜底）
- **Manifest SHA-256**：`593fd51f167529825f37041c58b7719c74f86d6200bfd15e65f7b0bac93d8df9`
- **前序回退基线**：`20261227-052832-9b5854`（Wave 20，26 个快照已备份）

## 3. 生产向量库增量入库与真实 Chrome 实机闭环复测（Wave 21r2）

- **向量库增量入库**：通过 `RAGEngine.add_documents()` 对 4 篇新增 Tier A `curated_v2` 文档执行零破坏增量入库（`INCREMENTAL_CHUNKS_ADDED: 10`，持久化至 `data-prod/vector_db`）并热重载服务。
- **DeepSeek DSML 泄露 P0 热修（`src/agent/tool_dispatcher.py`）**：首轮实机提问「武汉居民阶梯电价」时捕获 DeepSeek 偶发裸露 `<｜DSML｜calls>...</｜DSML｜calls>`；新增 `_strip_dsml_markup` 净化 + 有界 1 次无工具重试兜底后发布 `20261227-090050-1fc3fa`（20/20 探针全过）。
- **真实 Chrome Computer-Use 复测（`1440×900`）**：
  - **Console Errors: `0` / Console Warnings: `0` / 4xx-5xx: `0`**
  - **K2 本体 v2.5 + DSML 守卫（武汉电价）**：**PASS** — 干净中文准确输出湖北一档 `0.558 元/kWh`（上限 2160 kWh）、低谷 `22:00–06:00` 约 `0.408 元/kWh`、湖北电网因子 `0.4044 kg/kWh`，零 DSML 泄露，附 `[1]`/`[2]`/`[3]` `现行有效` 引文胶囊。
  - **K3 本地绿色 Wiki 页（`local.green_context`）**：**PASS** — 「我的资料 → 查看画像 Wiki」成功渲染 `本地绿色政策与排放口径（北京）`（`0.5554 kgCO2/kWh`、`0.4883 元/kWh`、`北京绿色生活季`、15% 国补）。
- **证据分级**：K4 对照为 `OFFLINE_SIM`，增量入库与线上 Chrome 实机验证为 `REAL_SERVICE_TECH`；未改动检索模型/排序权重、Jev 配置与论文正文。

## 1. 实际改动文件（共 8 个受管目标文件：4 新增 + 4 修改）

- **K1 权威绿色知识库扩容与来源治理**：
  1. `knowledge_base/curated_v2/ncsc_ghg_factor_db_v2_2026.md`（国家温室气体排放因子数据库第二版 576 因子与电力三口径适用边界，Tier A）
  2. `knowledge_base/curated_v2/cpcd_lifestyle_product_lca_china.md`（CPCD 2.0 / 2026 中国产品全生命周期温室气体排放系数库，ISO 14067，Tier A）
  3. `knowledge_base/curated_v2/water_heating_winter_space_heating_china.md`（热水器与冬季取暖强制国标 GB 21519/20665/29541 及能效对比，Tier A）
  4. `knowledge_base/curated_v2/international_carbon_factors_boundary_guide.md`（IPCC EFDB / UK DESNZ / US EPA / OWID 国际口径与中国本土边界红线，Tier A）
  5. `knowledge_base/sources.json`（更新 7 大可核查权威开放来源注册表）
- **K2 企业级本体图谱升级（v2.0 → v2.5）**：
  6. `src/knowledge/enterprise_ontology.py`：居民阶梯与峰谷电价由 6 省市扩充至 **15 个省市**（新增天津、重庆、湖北、陕西、山东、湖南、安徽、河南、福建）；补齐 `严寒(≤0°C)` 与 `大风(≥38km/h)` 天气安全硬守卫三元组；新增 CPCD 生活产品 LCA 节点与冬季取暖替代关系；新增零 LLM 成本 `summarize_local_green_context(city)` 函数。
- **K3 画像 Wiki × 本地绿色知识 Wiki 融合**：
  7. `src/user_profile/wiki_store.py`：新增 `local.green_context`（安全路径 `local_green.md`，已入 `_safe_path` 严格正则白名单），在 `sync_user()` 中按用户已确认城市确定性合成当地电网排放因子、阶梯/峰谷电价、碳普惠平台与国补摘要页，零额外模型调用。
  8. `src/user_profile/wiki_retrieval.py`：扩充 `home_energy` 检索词信号（`峰谷`/`排放因子`/`电网`/`碳普惠`/`以旧换新`），加速本地绿色 Wiki 页召回。

## 2. 验证命令与结果（`OFFLINE_SIM` + `REAL_SERVICE_TECH`）

- `wave21_unit`（`tests/test_wave21_kb_graph_wiki_20261227.py` + `tests/test_wave20_profile_memory_policy_20261227.py`）：**7/7 PASS**（4.41s）
- `k4_ablation_eval`（`scripts/run_kb_graph_wiki_eval_20261227.py`，不改任何检索模型或权重）：
  - `curated_v2` 专题文档 `10 → 14` 篇（全部通过去噪门禁，10 篇 Tier A）；
  - 本体图谱规模：**163 实体 / 111 关系**（15 省市电价 + 7 类天气硬门禁 + CPCD LCA）；
  - 20 题权威绿色知识对照：**基线 `0/20` → 升级后 `20/20`**（15 题新知识文档 **15/15 Top-1 精准命中**，5 题新城市电价与严寒约束 **5/5 命中**，耗时 `0.162s`）。
- 线上与本地探针：**20/20 PASS**（`all_ok: true`，`restarts: {"server": 0, "tunnel": 0}`，`status: "running"`）。

## 3. 限制与证据分级

- 本次 K4 对照为 `OFFLINE_SIM` 离线基准验证，生产服务可用性为 `REAL_SERVICE_TECH`；未改动向量/重排模型、检索排序权重、Jev 配置或论文正文。
