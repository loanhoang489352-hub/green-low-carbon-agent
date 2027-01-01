# Green Agent 企业级六大支柱演进实施、评测与受管上线记录（2026-12-18）

- **对应设计文档**：[docs/design/green-agent-enterprise-evolution-20261217.md](../design/green-agent-enterprise-evolution-20261217.md)
- **两层评测原始报告**：[docs/research/enterprise-evolution-20261217/eval_report.md](../research/enterprise-evolution-20261217/eval_report.md) · [eval_results.json](../research/enterprise-evolution-20261217/eval_results.json)
- **发布候选回执**：`.dev-run/enterprise-evolution-20261217/candidate_receipt.json`
- **公网核验回执**：`.dev-run/enterprise-evolution-20261217/live_verification_receipt.json`

## 1. 状态分层（设计 / 已实现 / 已验证 / 已部署）

| 能力支柱 | 设计 | 已实现 | 已验证 | 已部署 | 核验边界说明 |
|---|---|---|---|---|---|
| 1. 权威知识库 v2 + 分类存储 + Neo4j 企业级本体 v2 | 完成 | 10 篇 `curated_v2/`、`storage_router.py`、`enterprise_ontology.py`、本体 YAML v2.0.0 | Live Neo4j 同步（144 实体、92 关系、168 术语、20 关系类型）+ 实时多跳 Cypher 查询 + 39 项回归 | 已上线 `20261218-003244-f03c36`，`data-prod/knowledge_base/curated_v2/` 已同步并增量入库（917→953） | 未修改用户非 green-agent 节点（`PLAYER`/`COACH`/`TEAM`）；部分网络来源检索日期记录于各文档 YAML Frontmatter |
| 2. Memory v2（滑动窗口/滚动摘要/大内容外挂/Redis 分层 + CoALA 三区 + 三路 RRF） | 完成 | `redis_cache.py`、`offload_store.py`、`cognitive_memory.py`、`context_compactor.py`、`query_rewriter.py`、`retriever.py`、`rag_engine.py` | 14 项专项单测 + 3 臂离线对照评测 | 已上线 `20261218-003244-f03c36` | 本机未启动 Redis 进程（6379 关闭）且未装 `redis` 三方包，生产默认自动降级至 `LocalTTLCache` 并支持配置 `REDIS_URL` 零依赖直连 |
| 3. 两层评测（检索层 + 生成层离线对照） | 完成 | `tests/eval/green_two_layer_eval_v1.json`（20 题含 2 题越界拒答）、`src/evaluation/two_layer_eval.py` | 3 臂消融实跑并落盘 `eval_results.json` | 离线评测模块随 release 归档 | 属于确定性离线机制评测，不等同真实在线 LLM 端到端或真人采纳实证 |
| 4. Sandbox v2 + 领域能力包技能市场 + MCP 加固与扩展 + `asyncio` 并发引擎 | 完成 | `sandbox.py`、`sandbox_runtime.py`、`async_runtime.py`、`packs.py`、3 个 `packs/*/pack.json`、`mcp_green_domain_server.py`（5 工具）、`skills.py`/`skills.js`/`reports.py`/`doctor.py`/`loader.py`/`installer.py`/`mcp/client.py`/`mcp/server.py`/`llm/client.py` | 14 项单测 + 20 项技能市场回归 + 无头 Edge UI 与 DAG 拓扑弹窗视觉验收 + 线上 5 MCP 工具实时注册 | 已上线 `20261218-003244-f03c36`，`green-domain-mcp-server v2.0.0` 已在生产日志成功握手注册 | Windows 采用 Win32 Job Object（`KILL_ON_JOB_CLOSE` + 内存上限 + 代理断网）与 CSP 沙箱审计，非 Docker/VM 容器级隔离 |
| 5. 低碳出行 & 家庭节能双旗舰交互式 HTML 报告与论文理论显性化 | 完成 | `travel_reporter.py` + `travel_plan_report.html`、`html_reporter.py` + `energy_plan_report.html`、`energy/handler.py`、`travel/skills/catalog.py`、`behavior_closure.py`、`codex-stream.js`、`energy-report.js` | 无头 Edge 1280/390 视口交互测试 + 报告视觉截图验收 + `codex_stream_ui_20261217.cjs` 全过 | 已上线 `20261218-003244-f03c36`，公网静态资源 `?v=20261217.2` SHA256 100% 匹配 | 对私人 GPS 出发点仍遵循原有隐私门禁，不自动写入公开静态报告路径；未开展真实公网账号真人对照试验 |

> **合规声明**：本次借鉴的“Codex 级”架构模式（SandboxPolicy × ApprovalPolicy、受控并发、工具大输出外挂与滚动压缩、自然流式交互）均源自公开开源项目（`openai/codex` Apache-2.0）、CoALA 认知记忆架构与 MCP 协议规范，严格不触碰或逆向任何闭源/专有二进制软件。

---

## 2. 实际变更清单（受管发布 57 项运行时目标文件）

1. **配置与知识库 v2（12 项）**：
   - `config/low_carbon_ontology.yaml`（v2.0.0，16 实体类型 / 20 关系类型，向下兼容）
   - `config/mcp_servers.yaml`（注册第 3 个 stdio 服务 `green_domain_server`）
   - `knowledge_base/curated_v2/` 下 10 篇权威带 YAML 溯源元数据文档（31 省 2023 电网因子、6 省市阶梯峰谷电价、2025–2026 国补、GB 12021.2-2025/热泵能效、交通碳排因子、燃气/用水/光伏/V2G、6 城碳普惠平台、家庭节能全手册、低碳饮食与循环生活、知行鸿沟行为科学）
2. **领域能力包与 MCP 扩展（4 项）**：
   - `packs/low-carbon-travel-pack/pack.json`（7 Skill DAG + G1–G6 门禁）
   - `packs/household-energy-pack/pack.json`（6 Skill DAG + 4 门禁）
   - `packs/green-policy-audit-pack/pack.json`（4 Skill DAG + 2 门禁）
   - `scripts/mcp_green_domain_server.py`（`tariff_calculator`、`subsidy_matcher`、`carbon_inclusive_estimator`、`ics_action_reminder`、`ontology_reasoner`）
3. **知识本体、记忆、检索与评测（10 项）**：
   - `src/knowledge/{storage_router.py, enterprise_ontology.py, neo4j_projection.py}`
   - `src/memory/{redis_cache.py, offload_store.py, cognitive_memory.py}`
   - `src/rag/{query_rewriter.py, retriever.py, rag_engine.py}`
   - `src/evaluation/two_layer_eval.py`
4. **沙箱、异步、编排、双 HTML 报告与核心加固（26 项）**：
   - `src/utils/sandbox.py`、`src/agent/sandbox_runtime.py`、`src/agent/async_runtime.py`
   - `src/agent/{context_compactor.py, behavior_closure.py, skill_router.py, llm_wait.py, tool_runtime.py, tool_dispatcher.py}`
   - `src/agent/tools/extended.py`
   - `src/agent/{travel_reporter.py, html_reporter.py}` 与模板 `src/agent/templates/{travel_plan_report.html, energy_plan_report.html}`
   - `src/agent/energy/handler.py`、`src/agent/travel/skills/catalog.py`
   - `src/llm/client.py`、`src/mcp/{client.py, server.py}`、`src/server/lifecycle.py`
   - `src/server/routers/{reports.py, skills.py}`
   - `src/skill_market/{packs.py, doctor.py, loader.py, installer.py}`
5. **前端 UI 与能力包拓扑（5 项）**：
   - `web/{codex-stream.js, codex-ui.css, energy-report.js, skills.js, index.html}`（缓存版本升级至 `?v=20261217.2`）

**刻意排除的无关未提交工作区文件**（继续保留在工作区，未混入本次发布）：`src/memory/short_term.py`、`src/agent/commands.py`、`knowledge_base/sources.json`、`knowledge_base/增量更新/update_log.json`。

---

## 3. 两层评测离线对照结果（20 题：18 事实推理 + 2 越界拒答陷阱）

运行方式：`src/evaluation/two_layer_eval.py` 针对 `tests/eval/green_two_layer_eval_v1.json` 的三臂确定性离线消融：

| 评测臂 | 有效分块数 | 检索 Hit@5 | 检索 MRR@5 | 证据完整度 | 生成扎根率 | 数值单位精度 | 越界拒答率 | 知行支架覆盖 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Arm 0：旧知识库 + 旧检索 | 952 | 0.00% | 0.00% | 15.00% | 15.00% | 23.53% | 0.00% | 0.00% |
| Arm 1：新 KB v2 + 旧 2-way 原始求和 + 200 字截断 | 1000 | 95.00% | **95.00%** | 50.00% | 65.00% | 58.82% | 0.00% | 50.00% |
| **Arm 2：Enterprise v2（降噪 740 块 + 三路 RRF + 560 字证据窗 + 本体 v2 + 越界守卫）** | **740** | **100.00%** | 91.25% | **100.00%** | **100.00%** | **94.12%** | **100.00%** | **100.00%** |

- **如实记录权衡**：Arm 2 的 `Hit@5` 由 95% 升至 100%、证据完整度由 50% 翻倍至 100%、数值单位精度由 58.82% 升至 94.12%、越界拒答率由 0% 升至 100%，但多路查询改写 RRF 融合令 `MRR@5` 轻微回落（95.00% → 91.25%），体现了广度召回与首位排序之间的真实权衡，未做任何筛选或粉饰。

---

## 4. 测试与浏览器视觉验收

| 测试项 | 命令 | 结果 |
|---|---|---|
| 企业级六支柱专项单测 | `.venv\Scripts\python.exe -m pytest -q tests\test_enterprise_evolution_20261217.py` | **14 passed**（7.97s，含真实 stdio MCP 5 工具握手与计算、Win32/POSIX 沙箱、HTML CSP 审计、三路 RRF、CoALA 分区、Redis failover、异步并发提速与隔离） |
| 核心与回归全套测试 | 合并运行本体/Neo4j/记忆/压缩器/技能市场/出行 Harness/路径/四支柱/前端资产/节能规划与现代 HTMLReporter 用例 | **187 passed**（`test_knowledge_ontology.py`, `test_neo4j_projection_20261211.py`, `test_context_compactor.py`, `test_structured_memory_and_obsidian_sync_20261211.py`, `test_skill_market.py`, `test_travel_multiskill_harness_20261217.py`, `test_route_handler_loop13.py`, `test_thesis_antigravity_upgrade_20261217.py`, `test_chat_experience_asset.py`, `test_energy_handler_loop12.py`, 14 项现代 `HTMLReporter` 测试） |
| 无头 Edge 报告与技能市场包验证 | `node tests\enterprise_ui_reports_20261217.cjs` | **PASS**（`packCount: 3, svgNodes: 7`；1280/390 视口零横向溢出；滑块/计算器/障碍救援/.ics/DAG 拓扑弹窗交互全通；人工复核 5 张截图确认无原始 LaTeX、弹窗不透明居中） |
| Codex 流式 UI 回归验证 | `node tests\codex_stream_ui_20261217.cjs` | **PASS**（1440/1280/390/360px 零回归，修复 `.codex-ics-btn` 与 `.codex-code-copy` 样式隔离） |
| 历史遗留说明 | `tests/test_p14_integration.py` | 存在 13 项历史旧断言失败（旧版 AlpineJS 早已在 12/09 移除且 `final_report=False` 策略变更，与本次无关） |

---

## 5. 受管生产发布与公网核验回执

- **基础版本**：`20261217-232926-7d72b5`
- **当前线上版本**：**`20261218-003244-f03c36`**（`run_id=7d738b139dfe409e9ad81d50894408d5`）
- **文件完整性**：总文件 `649` 个 = `57` 个目标文件 + `592` 个非目标文件（全部逐一校验与基础版本 SHA256 一致）；`manifest_sha256 = 9d5e17e760993404362779993db83fcd61a1081d08d0ce29341b10ba5b1f23eb`
- **数据库热备**：`d:\green-agent\data-prod\.maintenance-backups\pre-enterprise-evolution-20261218-003244`（全部 **21 个生产 SQLite 数据库** `sqlite3.backup()` 完成且 `PRAGMA quick_check = ok`；切版前 `active_stream_runs = 0`）
- **离线预检**：直接在冻结目录 `.public-run\releases\20261218-003244-f03c36` 执行全部 11 模块导入、3 领域能力包 `doctor_packs`（`healthy=3, unhealthy=0`）、本体（144/92）与 `/api/packs` 路由注册检查，输出 `FROZEN_ENTERPRISE_PREFLIGHT_OK`
- **公网与本机双端实测**（`live_verification_receipt.json`，`all_ok: true`）：
  - `public_server.py status`：`status=running`、`supervisor_alive=true`、`local_ready=true`、`mode=named_tunnel`、`public_url=https://greenagent.top`、`restarts={server:0, tunnel:0}`
  - `http://127.0.0.1:8001` 与 `https://greenagent.top` 均满足：`/api/ready` `200 ready=true`、`GET /` `200` 且包含全部 4 项 `?v=20261217.2` 引用、`codex-ui.css`/`codex-stream.js`/`energy-report.js`/`skills.js` 与冻结包 **bit-for-bit SHA256 100% 一致**
  - 安全门禁：匿名访问 `/api/packs`、`/api/packs/detail`、`/api/skills/installed` 均返回 `401`
  - 生产日志确认：`green-domain-mcp-server v2.0.0` 握手成功并注册全部 5 个领域 MCP 工具；`curated_v2` 增量嵌入入库（`917 → 953`）；`BM25` 重建 `791` 清洁分块；`sync_configured_neo4j` 自动同步成功
  - Live Neo4j 多跳推理验证：`shanghai_backend=neo4j_live`（4 命中，首位精确命中上海阶梯峰谷电价）、`ttm_backend=neo4j_live`（2 命中，首位精确命中 TTM 准备阶段 If-Then 执行意图支架）

### 回退步骤（若需回退至 `20261217-232926-7d72b5`）
1. 停止当前监督器：`.venv\Scripts\python.exe scripts\public_server.py stop`
2. 恢复旧版发布指针：`Copy-Item .dev-run\enterprise-evolution-20261217\release.json.prev-20261217-232926-7d72b5 .public-run\release.json -Force`
3. 重启受管监督器：`.venv\Scripts\python.exe scripts\public_server.py run`（如需回退库表，可从 `data-prod\.maintenance-backups\pre-enterprise-evolution-20261218-003244` 恢复）

---

## 6. 限制与下一步建议

1. **Redis 现网接入**：当前已实现零依赖 RESP2 客户端与自动降级，若后续在宿主或服务器启动 Redis 服务，仅需在 `.env` 配置 `REDIS_URL=redis://127.0.0.1:6379/0` 即可启用多进程共享缓存。
2. **线上真实端到端行为研究**：本次完成的是架构工程、离线两层消融、无头浏览器交互与公网资源/安全/本体上线验证；后续论文实证阶段仍需独立设计自然人招募或真实在线多轮对照实验，不得用离线评测直接外推真实碳减排收益。
3. **论文同步更新**：若需要将“分类存储 + Neo4j 企业级本体 v2 + CoALA 认知记忆 + 三路 RRF 两层评测 + 领域能力包 + 双旗舰交互 HTML 报告”同步写入硕士论文最新版本，可基于 `docs/research/enterprise-evolution-20261217/eval_results.json` 与本操作记录增量修订。
