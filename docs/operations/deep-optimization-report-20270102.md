# Green Agent 深度实测核查与高 ROI 控成本放大优化实施报告（2027-01-02）

- **日期**：2027-01-02
- **设计方案**：[deep-optimization-plan-20270102.md](../design/deep-optimization-plan-20270102.md)
- **交付状态**：**已受管发布上线 `20270102-074201-fe7d50` 并完成双端 28/28 只读探针核验（`all_ok=true`、`restarts: {server: 0, tunnel: 0}`、`supervisor_alive=true`）**
- **发布基线**：线上实际运行版 `20270102-065827-9b8650`（合并本轮 27 份核心代码与前端文件，共 859 文件，`manifest_sha256=adf286506a6f34ee33f5d1de805a66e67f8e8cc4df059b3d52af4f464d88f2a7`；独立 `Win32_Process` 常驻 `run_id=ac7f9ffe1d8c4b6a9b935e68045bbc81`）
- **生产库热备**：26/26 库在线热备通过 `PRAGMA quick_check`，目录 `D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270102-074201-fe7d50`
- **一键回滚命令**：`python scripts/publish_deep_opt_20270102.py rollback`（无损回退至 `20270102-065827-9b8650`）
- **线上 `/api/health` 沙箱探针实测**：`sandbox.status == "ok"`（`backend="local", job_enforced=true, env_sanitized=true, temp_writable=true, docker_available=false`）

---

## 一、深度实测核查核心结论（直接回答三大关键问题）

### 1.1 沙箱代码运行到底是不是真实的？
- **结论：是真实的 OS 子进程运行（非 mock），且本轮已补齐 6 项低成本高 ROI 强加固与运行态自检。**
- **真 OS 隔离**：`sandbox_python_calc` → `run_isolated_python_calc` → `LocalJobExecutor` → `run_sandboxed` 启动真实 `python -I` 隔离进程，在 Windows 上绑定真实 `Win32JobObject`（`KILL_ON_JOB_CLOSE`、`PROCESS_MEMORY`、**本轮新增 `JOB_OBJECT_LIMIT_JOB_MEMORY`**、`ACTIVE_PROCESS=16`、`JOB_TIME`）；`sandbox_env()` 净化所有秘钥类环境变量。
- **宿主机 Docker 状态**：已安装 Docker 29.5.2 与 WSL2，但本机 Docker Desktop 守护进程当前未启动（`is_docker_available() == False`），实容器 `docker inspect` 诚实标注为「待宿主机启动 Docker 后复验」。
- **本轮沙箱加固落地**：
  1. `src/utils/sandbox.py`：新增 `JOB_OBJECT_LIMIT_JOB_MEMORY`（防多子进程内存倍增）、`require_job=True` fail-closed、流式有界 stdout/stderr 读取（防父进程 OOM）、`run_sandboxed()` 内置敏感目录（如 `data-prod`）拦截；
  2. `src/utils/sandbox_docker.py`：容器命名 `--name green-sbx-<uuid8>` 并在超时/finally 强制 `docker rm -f` 防泄露；停用或 `require_container=True` 无 Docker 时硬拒绝（`host_fallback=0`）；
  3. `src/utils/egress_guard.py`：新增 `safe_urllib_urlopen()` 真实固定 IP 拨号 + 逐跳 302 校验（302 跳转至私网/元数据 IP 时目标连接尝试为 `0`）；
  4. `src/agent/sandbox_runtime.py` + `src/server/health.py`：新增 `sandbox_self_check(challenge, force)` 随机挑战回执 + 临时目录可写 + canary 环境变量隔离自检，并在 `/api/health` 暴露只读摘要；
  5. `src/mcp/streamable_client.py`：接入 `egress_guard.validate_egress_url()` 与 `follow_redirects=False`。

### 1.2 MCP 充足度现状与本轮补强
- **现状核查**：`config/mcp_servers.yaml` 已配置 5 个公共启用服务（`green_domain_server`、`rail_server`、`real_data_server`、`outdoor`、`amap`）+ 2 个私人连接器（`caldav`、`obsidian`），`mock_server`/`mock_http_server`/`github`/`notion` 为关闭态（`enabled: false`）。
- **本轮针对性补强（零外部 Key、零额外常驻进程）**：在现有 `scripts/mcp_green_domain_server.py` 原地新增 3 个高价值确定性 MCP 工具（总计 9 个免 Key 本地工具），并在 `config/mcp_servers.yaml` 清晰标注「本地免 Key 可用」与「需外部 Key 启用」边界：
  1. `time_anchor`：权威 `Asia/Shanghai`（及任意 IANA 时区）日期/时间/工作日与峰谷电价季节锚定，根治跨年与日期幻觉；
  2. `appliance_payback_calc`：确定性家电换新节电/省钱/减碳/回本期求解，内置 2027 国补退坡校验；
  3. `commute_carbon_compare`：7 种通勤方式（步行/骑行/电单车/地铁/公交/纯电/燃油）确定性碳排、费用与碳普惠积分对比。

### 1.3 当前 Agent 到底有没有真实联网搜索能力？缺什么？如何补强？
- **原状短板**：`LiveSearchTool`（`src/agent/tools/extended.py`）此前仅硬编码 Tavily API，未配置 `TAVILY_API_KEY` 时直接退化失效；未接入 `egress_guard`；无权威政务域名加权与结构化引文透传；`WebSearcher` 除天气外多为静态 mock。
- **本轮联网补强**：
  1. 全链路接入 `egress_guard` + `_NoRedirectHandler`（302 跳转私网/非授权目标连接尝试为 0）；
  2. 付费端（Tavily）遇到 HTTP 429 最多重试 1 次后自动降级至**免 Key DuckDuckGo HTML/Lite 兜底源**，无 `TAVILY_API_KEY` 时亦可自动走免 Key 源；全部失败时返回 `degraded=True`、`verification_status="待核验"`，绝不编造现行政策结论；
  3. 权威域名加权（`ndrc.gov.cn`/`mee.gov.cn`/`nea.gov.cn`/`gov.cn`/`12306.cn`/`sgcc.com.cn`/`csg.cn`），返回含 `url`/`published_date`/`snippet`/`authority_tier` 的结构化引用并透传至 `core.py` `knowledge_refs`；
  4. 内存 TTL 缓存严格边界：`now >= expires_at`（含 `now == expires_at`）禁止直接复用。

---

## 二、高 ROI 优化前后对照表

| 维度 | 优化前痛点 | 优化后改动与实测结果 | 改动文件 |
|---|---|---|---|
| **控成本（Token/QPS）** | `_react_system_prompt` 每轮倾倒 ~30 工具说明；`chat_react` 重复意图识别与 RAG 窗口；`TravelPlanningTool` 无视 `mode` 顺序打满 4 次高德接口；geocode 无缓存 | 渐进式裁剪时跳过全量工具倾倒（单步省 1.5k–3k 输入 token）；去除重复调用；`TravelPlanningTool` 按 `mode` 短路（`mode="walking"` 仅发起 1 次 direction 调用而非 4 次）；新增线程安全 geocode/weather TTL 缓存 | `src/agent/core.py`、`src/agent/tools/extended.py` |
| **出行与节能体验修复** | 节能微表单「月均用电260度/夏天空调26度」被后端静默丢弃；出行风速 `wind_kmh` 永久空白；`北京市` 触发未知城市；`"变频空调"` 匹配失败；跨城地标锚点漂移；公交备选线路票价重复累加 | 打通微表单前端校验与后端 `domain_mining` 完整提取（3/3 字段全命中）；修复 `wind_kmh ?? wind_kph` 与 `hasRouteGeometry`；清洗城市后缀与描述性家电匹配；修复 `revise()` 绑定与 `buslines[:1]` | `src/user_profile/domain_mining.py`、`src/agent/energy/{policies,intake,planner,handler}.py`、`web/{index.html,energy-card.js,travel-map.js}` |
| **6 大前沿高危边界** | 缺跨零点实时延误回退、缺臭氧 O3 叠加高温闸门与口罩误导拦截、缺 2027 国补退坡硬告警、缺午间光伏双谷与阶梯边际、HA 负值未拆倒送、IPMVP 缺显式 `unverified` 原因码 | 全部 6 项高危边界逐项落地并纳入自动化测试断言 | `src/agent/travel/{multimodal_optimizer,plan_check}.py`、`src/agent/energy/{lcc_and_pv_scheduler,meter_and_ha_adapter,ipmvp_baseline}.py`、`src/agent/tools/energy_bill_compare.py` |
| **前端高体感 UX 与适配** | 360px 引用弹窗溢出、移动端输入 `<16px` 触发缩放；1280px 活画布路线双列挤压；断网/500 偶现裸错且丢草稿 | 360px 零横向溢出 + 16px 防缩放；1280px 活画布单列；`online/offline` 横幅、`localStorage` 记忆城市、分级中文人话报错（零堆栈/裸 500）、失败保留草稿 + `一键重试`、中英切换保草稿、XSS 转义 | `web/{codex-ui.css,index.html,chat-composer-v2.js,stream-client.js}` |

---

## 三、正常 / 异常 / 边界全量测试验收结果

| 验收套件 | 命令 | 结果 | 覆盖重点 |
|---|---|---|---|
| **新增深度优化矩阵（Normal / Abnormal / Boundary）** | `$env:PYTHONPATH="src"; .venv\Scripts\pytest.exe tests/test_deep_opt_matrix_20270102.py -v` | **24 passed, 0 failed** | `CE-12.1`（08:40/08:45/08:46/空班次待核验）、`CE-12.2`（280/28 vs 620/62、缺天数返 `None`、0 vs 缺测均不自动核证）、`CE-12.3`（随机挑战+临时可写+停用 `host_fallback=0`+超时树清零+有界输出）、`CE-12.4`（官方引文+429 最多重试 1 次转免 Key 兜底再返待核验+TTL `now==expires_at` 禁复用+302 SSRF 0 连接）、6 大前沿边界、3 个新免 Key MCP 工具、mode 短路与提示裁剪 |
| **全量 M0–M5 + 沙箱 + 出行/节能/MCP/安全回归（49 组有效套件）** | `$env:PYTHONPATH="src"; .venv\Scripts\pytest.exe <49 组套件> -q` | **717 passed, 0 failed**（注：旧版已被 `test_skill_market_state_20270101.py` 取代的 `test_market_state_20270101.py` 属既有未触碰文件，未改动 `skill_market`） | 涵盖 M0–M5 全部反例（CE-8.1~11.3）、沙箱真实子进程、出行/节能主链路、MCP、安全与健康检查 |
| **新增 4 视口 Playwright E2E** | `$env:NODE_PATH=(npm root -g); node tests/deep_opt_ui_20270102.cjs` | **4/4 视口全过（`pageerror=0, console.error=0`）** | `1280×800`、`360×740`、`1440×900`、`390×844`：覆盖 `N-01~N-04`、`E-01~E-05`、`B-01~B-05`、零横向溢出、活画布单列、弱网横幅、分级报错、草稿保留、XSS 防护 |
| **既有 Playwright UI 回归** | `tests/pack_turn_ui.cjs`、`tests/chat_experience_ui.cjs`、`tests/location_initialization_ui.cjs`、`tests/travel_map_ui.cjs`、`tests/staged_ux_studio_ui_20261218.cjs` | **全部通过（0 failed）** | 既有聊天、定位、高德地图、技能包多视口与工作台零回归 |

---

## 四、已知限制与下一步建议

1. **Docker 实容器复验**：本机 Docker Desktop 当前未运行（`is_docker_available()==False`），`DockerContainerExecutor` 的 `--name` + `docker rm -f` 已通过命令校验与单测验证，待宿主机启动 Docker Desktop 后补跑实容器 `docker inspect`。
2. **线上部署**：已按群主指令完成受管发布 `20270102-074201-fe7d50` 并完成双端 28/28 只读核验（`all_ok=true`、`restarts={server:0,tunnel:0}`），同时保留 26 库热备与一键回滚。
3. **测试范围声明**：本轮测试属离线模拟与本机真实进程/浏览器技术验证（`OFFLINE_SIM` / `REAL_SERVICE_TECH`），不直接推导自然人行为采纳率或实际减排收益。
