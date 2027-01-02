# Green Agent 深度实测核查与高 ROI 控成本放大优化方案（2027-01-02）

- **日期**：2027-01-02
- **范围**：绿色低碳出行、个性化家庭节能、沙箱真实运行与零信任加固、MCP 充足度与联网搜索补强、核心链路控成本（Token/延迟/API 配额）、前后端体验修复及正常/异常/边界全覆盖测试
- **边界与约束**：保护当前脏工作树，不修改 `data-prod/` 生产数据，不自动部署公网服务，不执行 `git commit` / `git push`；不更改检索权重或 Jev 需用户拍板的阈值；严格区分离线模拟、真实服务技术验证与自然人行为实测。

---

## 一、第一步：全链路深度实测核查结论（基于源码与实机探针）

### 1.1 沙箱代码运行真实性实测结论

**结论：当前沙箱执行是真实的 OS 子进程运行（非 mock），但处于「Win32 Job Object + AST 静态白名单（L1.5）」阶段，存在 5 处高价值低成本可补齐的加固缺口。**

| 维度 | 实测现状（文件与行号） | 隔离性质 | 实测缺口 |
|---|---|---|---|
| Python 计算执行 | `SandboxPythonCalcTool` (`src/agent/tools/meta_tools.py:19-90`) → `run_isolated_python_calc` (`src/agent/sandbox_runtime.py:127-211`) → `LocalJobExecutor` (`src/utils/sandbox_docker.py`) → `run_sandboxed` (`src/utils/sandbox.py:382-462`) | **真 OS 子进程**（`python -I` + `TemporaryDirectory` + `CREATE_NO_WINDOW`） | 实测 `run_isolated_python_calc` 返回 `ok=True, job_enforced=True, backend=local` |
| Win32 资源与进程树 | `Win32JobObject` (`src/utils/sandbox.py:227-361`) 绑定 `KILL_ON_JOB_CLOSE`、`PROCESS_MEMORY`、`ACTIVE_PROCESS(16)`、`JOB_TIME` | **真 OS 强制** | 1) 仅设单进程 `ProcessMemoryLimit`，未设总 `JOB_OBJECT_LIMIT_JOB_MEMORY`；2) `assign()` 失败时默认 `job_enforced=False` 放行，缺 fail-closed 开关 |
| Docker 容器执行器 | `DockerContainerExecutor` (`src/utils/sandbox_docker.py:288-401`) + `validate_docker_command` 5 项安全基线硬校验 | **真容器（需 Docker 守护进程）** | 本机已装 Docker 29.5.2，但 Docker Desktop 引擎当前未启动（`is_docker_available()==False`）；超时仅 kill CLI 未 `docker rm -f <name>` |
| 出网与 SSRF 防护 | `src/utils/egress_guard.py:1-413` 完整实现私网/环回/元数据/八进制/十六进制/整数/IPv4-mapped/302 重定向阻断与 DNS pinning | **工具已写但覆盖极窄** | 仅接入 `src/mcp/client.py` 与 `meter_and_ha_adapter.py`；**`LiveSearchTool`（`extended.py:299`）与 `StreamableHTTPClient`（`streamable_client.py:41`）均未接入** |
| I/O 缓冲、路径与可观测性 | `sandbox.py:435-438` 先全量 `proc.communicate()` 后截断；`src/server/health.py:179-222` 无沙箱探针 | **存在 OOM 与盲区** | 1) 恶意输出可在超时前撑爆父进程内存；2) 缺 `sandbox_self_check()` 运行态自检与 `/api/health` 暴露；3) `run_sandboxed()` 未直接校敏感路径 |

### 1.2 MCP 充足度与联网搜索能力实测结论

**结论：本地垂直低碳 MCP 底座已较扎实（5 个公共服务共 14 工具 + 2 个私人连接器），但缺权威时钟/时区锚定与轻量确定性算子；联网搜索存在明显单点短板（仅硬编码 Tavily，无 Key 即完全失能、未接入 `egress_guard`、无权威域名加权与结构化引文透传）。**

1. **公共 MCP 服务现状（`config/mcp_servers.yaml`）**：
   - **已真实本地可用（零外部 Key）**：`green_domain_server`（6 工具：`tariff_calculator`、`subsidy_matcher`、`policy_validity_checker`、`carbon_inclusive_estimator`、`ics_action_reminder`、`ontology_reasoner`）、`real_data_server` 的 `carbon_calc` / `weather`、`outdoor` 的 AQI 部分、`rail_server`（`rail_tickets` 依赖 node 与 12306 连通性）。
   - **需外部 Key 启用**：`amap`（`charging`/`traffic` 需 `AMAP_MCP_KEY`/`GAODE_API_KEY`）、`real_data_server` 的 `geocode`/`transit_route`、`outdoor` 预警（需 `QWEATHER_API_KEY`）；私人连接器 `caldav`/`obsidian` 需用户个人绑定。
   - **Mock / 关闭态**：`mock_server`、`mock_http_server`、`github`、`notion` 均为 `enabled: false`。
2. **联网搜索现状**：
   - `LiveSearchTool`（`src/agent/tools/extended.py:149-318`）仅支持 Tavily API，本机未设 `TAVILY_API_KEY` 时直接返回 `degraded=True`，完全无免费兜底；`src/utils/web_search.py` 除天气外其余多为 2026-04 静态 mock 字符串。
   - 未接入 `egress_guard`，无 302 跳转校验，无 429 限流有界重试（最多 1 次）与自动切换免 Key 源，未将联网来源透传至 `knowledge_refs`，且 `chat_react` 中硬编码 `'evidence_status': 'unverified'`。

### 1.3 出行、家庭节能、Core 成本与前后端审计结论

1. **核心成本与延迟浪费点**：
   - `src/agent/core.py:2549, 2938-2963`：`_react_system_prompt()` 每次把全量 ~30 个工具说明拼入系统提示文本，即便渐进式技能披露已裁剪 OpenAI `tools=` 仍每步多耗 1.5k–3k 输入 token；且 `chat_react` 重复调用 `intent_recognizer.recognize()`（`core.py:2544`）与 `get_evidence_window()`（`core.py:2527` 与 `2606`）。
   - `src/agent/tools/extended.py:541-570, 720-955`：`TravelPlanningTool.execute()` 未把 `mode` 传入 `_gaode_route()`，即使只要 `walking`/`transit` 也顺序打满 4 次高德路径接口再丢弃 3 路结果；`_gaode_geocode` 无 TTL 缓存，`_weather_ttl_cache` 无线程锁。
2. **高优先级功能与体验缺陷**：
   - **节能精算微表单断链**（`web/energy-card.js:188-211` vs `src/user_profile/domain_mining.py:183-192`）：表单提交「月均用电约260度，家里3口人，夏天空调常设26度」，但后端仅解析「电费(元)」且空调正则要求句首为「我家/家里」，导致 3 个字段静默丢失 2 个！
   - **出行风速永久空白**（`extended.py:1204` `wind_kmh` vs `web/index.html:5954` `wind_kph`）与仅含 `geometry_segments` 路线被误判无地图数据（`index.html:5901`、`travel-map.js:211`）。
   - **跨城锚点漂移**（`extended.py:704`）：`origin="当前位置"` 在北京时查「西湖」等外地地标，会被 `scoped(..., "北京市")` 错误覆盖为北京同名 POI；公交备选线路在 `extended.py:849` 未切 `[:1]` 导致票价重复累加；骑行/驾车/步行未识别 `CUQPS` 限流。
   - **节能城市与家电匹配缺陷**：`intake.py:76` `_city_known("北京")` 误查拼音键返回 `False` 导致重复追问城市；`policies.py:217` 未去 `"市"` 导致 `"北京市"` 触发 `GUARD_UNKNOWN_CITY`；`planner.py:659` 精确匹配导致 `"变频空调"`/`"双开门冰箱"` 匹配失败；`handler.py:528` `revise()` 丢失 `max_difficulty` 与 `constraint_application` 绑定。
   - **高危领域边界缺口（含 2025–2027 前沿政策与工程实践）**：
     1. 跨零点联程（如 `23:50 -> 00:15`）与实时延误吞掉缓冲：需用带时区时间戳计算，不可用 `HH:MM` 字符串相减，延误导致不可达时标 `connection_infeasible` 并提供夜间回退；
     2. 高温 + 臭氧（O3）叠加安全闸门：`max(AQI_overall, AQI_O3, AQI_PM25) > 200` 硬禁户外骑行，`>=37℃` 暂停午后骑行、`>=40℃` 禁露天骑行，拦截「戴普通口罩高强度骑行」误导建议；
     3. 2027 国补退坡校验：传统大家电在 2027 年无有效地方补贴时强制 `subsidy_cny=0` + `NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL` 告警；
     4. 午间光伏双谷段（夜间谷 + `11:00–14:00` 午间光伏谷）+ 居民阶梯跨档边际电价；
     5. HA 光伏倒送负值与 `W/kW` 单位归一：`unavailable/unknown` 置 `None`，负值拆为 `grid_export_power = abs(val)`、`grid_import_power = 0`；
     6. IPMVP 短样本/低 $R^2$/高 CV-RMSE 强制标 `unverified` 并写原因码，严禁计入已核证节能汇总。
   - **前端高体感与响应式问题**：
     1. 360px 窄屏 `.ga-cite-popover` 横向溢出、微表单输入 `<16px` 触发 iOS 自动放大；
     2. 1280px 宽屏右侧活画布内 `.travel-card-routes` 强排两列过挤；
     3. 发送失败/断网/超时需保留输入草稿与就地「一键重试」、分级人话报错（禁裸 500/英文堆栈）、监听 `online/offline` 弱网横幅、`localStorage` 记忆常用城市与定位失败平滑降级、首屏快捷胶囊明确仅预填不代发、中英切换不丢输入草稿。

---

## 二、成本控制 vs 效果放大技术选型矩阵与理由

> 独立算例按单环节边际收益评估，**不可简单线性相加**。

| 优先级 | 技术方向 | 推荐选型 | 替代方案（未选及理由） | 成本控制效果 | 体验/准确率放大效果 |
|---|---|---|---|---|---|
| **P0** | 数值/规则计算 | **确定性 Python 求解器优先**（电价阶梯、碳排、联程换乘、家电回本期、通勤对比、IPMVP OLS） | 让 LLM 直接推理计算（token 贵、幻觉率高、不可复核） | 零 LLM 计算 token，延迟 `<5ms` | 100% 数值可复现，零算术幻觉 |
| **P0** | 上下文与工具编排 | **结构化 JSON 状态机 + 渐进式工具裁剪**（`_react_system_prompt` 不再重复倾倒全量 30 工具；去重意图识别与 RAG 窗口构造） | 全量历史 + 全量工具文本每轮透传（~8k token） | 单轮输入从 ~8k 压至 ~2k（输入费降 ~75%） | 降低模型注意力稀释与误调工具率 |
| **P1** | 模型分层路由 | **规则/轻量模型处理意图与提取，强模型仅处理复杂推理**；低置信最多升级 1 次（默认 `GREEN_AGENT_LOOP_DECIDER=rules`） | 全量请求直打旗舰大模型 | 简单问答/表单流零或极低模型开销 | 响应速度显著提升，预算可控 |
| **P1** | 前缀缓存（KV-Cache） | **固定公共指令前置，动态每轮状态后置**（保持历史与前缀稳定） | 挥发性字段插在 system prompt 头部破坏前缀命中 | 命中 DeepSeek/OpenAI Prefix Cache 降本 50–90% | 多轮长对话首字延迟（TTFT）明显下降 |
| **P2** | 语义/FAQ 缓存 | **仅限公开稳定纯事实问答**（`__shared_faq_v1__`）；**严格禁用**于个人账单、实时车次、补贴资格判断 | 全局无差别语义缓存（高风险泄露隐私与返回过期实时数据） | 公共高频问答零模型调用 | 兼顾速度与隐私/时效零风险 |
| **P0** | 家庭节能基线方法 | **Top-Down 账单 + 气象回归（CalTRACK / IPMVP Option C 思路）** | 重型高频 NILM（需昂贵高频采表硬件 + 深度模型维护成本高、普通家庭不可及） | 仅需月度账单 + 免费气象数据，部署成本近乎为零 | 普通家庭 1 分钟可用，结合拟合门禁杜绝伪节能 |
| **P0** | 沙箱执行底座 | **Windows：Win32 Job Object（补 `JobMemoryLimit` + fail-closed + 流式截断 + `egress_guard` 固定 IP 拨号）**；交互复核可用 Windows Sandbox；**Linux 自动化首选 Rootless Docker + cgroup v2（不可信负载加 gVisor）** | 纯 AST 软防护（可绕过）或强绑常驻重型云 VM（运维成本过高） | 复用本机 OS 能力，零额外云费用 | 进程树/内存/超时/出网真实可观测、可验证 |
| **P0** | 联网与 MCP 最小高 ROI 组合 | **高德 MCP（地理编码/路线/天气）+ 自建只读权威检索（ndrc/mee/nea/gov.cn + 12306）+ 免 Key DuckDuckGo HTML/Lite 兜底 + 可选 Tavily/Brave（$5/千次，摘要不充当核证依据）**；统一经 `egress_guard` 出网，严禁外传户号/原账单；在现有 `mcp_green_domain_server.py` 原地新增 `time_anchor`、`appliance_payback_calc`、`commute_carbon_compare` | 接入大量付费第三方聚合 API 或多开独立 MCP 进程（维护与内存开销大） | 无 Key 也能真实联网检索；复用单进程 MCP 零额外内存 | 联网不断流、权威来源加权、日期/时区零幻觉 |

---

## 三、第二步：高 ROI 工程落地清单

1. **控成本与核心性能（Track A）**：
   - `src/agent/core.py`：当渐进式工具裁剪生效时，`_react_system_prompt()` 不再倾倒全量 30 工具说明；移除 `chat_react` 重复的 `intent_recognizer.recognize()` 与重复 `get_evidence_window()`；联网搜索命中结果透传至 `knowledge_refs`。
   - `src/agent/tools/extended.py`：`TravelPlanningTool._gaode_route()` 按 `mode` 短路（只请求所需出行方式），`_gaode_geocode` 增加线程安全 TTL 缓存，`_weather_ttl_cache` 加 `threading.Lock`，修复 `buslines[:1]` 票价累加、跨城地标锚点漂移与骑行/驾车/步行限流识别。
2. **出行与家庭节能领域修复与 6 大前沿边界（Track B）**：
   - `src/user_profile/domain_mining.py`：支持「月均用电 X 度」解析并自动估算电费，放宽空调设定温度正则匹配「夏天空调常设26度」；
   - `src/agent/energy/policies.py`、`intake.py`、`planner.py`、`handler.py`：修复 `"北京市"`/`"   "` 清洗、`_city_known("北京")`、`"变频空调"` 子串匹配、`revise()` 参数与 `constraint_application` 绑定、单调阶梯反演与 2027 国补退坡 `NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL` 告警；
   - `src/agent/travel/multimodal_optimizer.py` & `src/agent/travel/plan_check.py`：支持带时区时间戳跨零点联程与实时延误 `connection_infeasible` 夜间回退；补齐高温（`>=37℃` 暂停午后 / `>=40℃` 禁露天）+ 臭氧 `max(AQI_overall, AQI_O3, AQI_PM25) > 200` 叠加安全闸门及口罩误导拦截；
   - `src/agent/energy/lcc_and_pv_scheduler.py`、`meter_and_ha_adapter.py`、`ipmvp_baseline.py`：支持多谷段数组（夜间谷 + `11:00–14:00` 午间光伏谷）+ 阶梯边际电价；HA `W/kW` 单位归一与负值拆分 `grid_export_power`/`grid_import_power`；IPMVP 短样本/低 $R^2$/高 CV-RMSE 显式标 `unverified` 与原因码；
   - `src/agent/tools/energy_bill_compare.py`：确保缺失天数/日期返回 `change=None`、实测 `0` 返回 `-100%` 而缺测返回 `None` 且均不自动核证节能。
3. **沙箱真实运行加固与自检（Track C）**：
   - `src/utils/sandbox.py`：补充 `JOB_OBJECT_LIMIT_JOB_MEMORY`、`require_job` fail-closed、流式有界 stdout/stderr 读取防父进程 OOM、`run_sandboxed()` 内置 `check_sensitive_path_access()`；
   - `src/utils/sandbox_docker.py`：容器命名 `--name green-sbx-<id>` 并在超时/finally 强制 `docker rm -f`，新增 `require_container=True` 无宿主回退（`host_fallback=0`）；
   - `src/utils/egress_guard.py`：提供 `safe_urllib_urlopen()` 真实固定 IP 拨号 + 逐跳 302 拦截；
   - `src/agent/sandbox_runtime.py` & `src/server/health.py`：新增 `sandbox_self_check()` 随机挑战回执与 canary 隔离自检，并在 `/api/health` 暴露只读摘要。
4. **联网搜索与 MCP 针对性补强（Track D）**：
   - `src/agent/tools/extended.py`（`LiveSearchTool`）：接入 `egress_guard`、`429` 最多重试 1 次后自动降级免 Key DuckDuckGo HTML/Lite 源、权威政务域名（`ndrc.gov.cn`/`mee.gov.cn`/`nea.gov.cn`/`gov.cn`/`12306.cn`）加权、严格 TTL 边界（`now >= expires_at` 禁直接复用）、全失败返「待核验」且无现行结论、返回链接+日期+匹配片段；
   - `src/mcp/streamable_client.py`：接入 `egress_guard.validate_egress_url()`；
   - `scripts/mcp_green_domain_server.py`：原地新增 3 个零外部 Key 高价值确定性 MCP 工具：`time_anchor`、`appliance_payback_calc`、`commute_carbon_compare`。
5. **前端高体感 UX 与响应式修复（Track E）**：
   - `web/index.html`、`web/energy-card.js`、`web/travel-map.js`、`web/codex-ui.css`、`web/chat-composer-v2.js`、`web/stream-client.js`：
     - 修复风速 `wind_kmh ?? wind_kph`、`hasRouteGeometry`、节能精算微表单校验与文案对齐；
     - 360px `.ga-cite-popover` 防溢出 + 移动端输入 `16px`；1280px 活画布 `.travel-card-routes` 单列防挤压；
     - 静态快捷胶囊仅预填不代发、`localStorage` 记忆常用城市与定位失败降级、发送失败/断网/超时保留草稿与就地「一键重试」、分级人话报错（严禁英文堆栈/裸 500）、`online/offline` 弱网提示、中英切换不丢草稿。

---

## 四、第三步：全量验收测试与回退方案

1. **新增后端测试套件 `tests/test_deep_opt_matrix_20270102.py`**：
   - 完整覆盖 **Normal / Abnormal / Boundary** 三大维度；
   - 精确落实 **`CE-12.1 ~ CE-12.4`** 四大红线；
   - 精确落实 **6 大前沿高危边界**（跨零点/延误、高温+O3、2027国补、午间光伏双谷+阶梯、HA光伏负值+单位、IPMVP 短样本防伪节能）。
2. **新增 Playwright E2E 测试套件 `tests/deep_opt_ui_20270102.cjs`**：
   - 4 视口（`1280×800`、`360×740`、`1440×900`、`390×844`）零横向溢出；
   - 全用例硬门槛 `pageerror == 0`、`console.error == 0`；
   - 覆盖 `N-01~N-04`、`E-01~E-05`、`B-01~B-05`。
3. **回归验收**：全量复跑既有 751+ 项 Python 回归（0 failed）+ 新增矩阵测试（0 failed）+ 4 视口 Playwright E2E（0 failed）。
4. **回退方案**：所有改动仅限本地工作树（不触碰 `data-prod/` 与公网受管发布），若任一模块需回退，可通过 `git checkout -- <file>` 精确恢复单文件（不执行全局 `git reset` 以保护原有未提交工作）。
