# M0–M5 全量收官总报告（Wave 4 · 8/8 技能包满编上线 + 毕业论文三大实验评测套件）

- **日期**：2027-01-02
- **任务 ID**：`task_3e42ba6d03e5`（收官交付）· `task_0dc2c768d93f`（H03 受管发布与 Git 同步）
- **状态**：**已受管发布上线 `20270102-024949-e0e598` 并完成双端 28/28 只读核验（`all_ok: true`、`restarts: {server: 0, tunnel: 0}`）**；本地 50 组 Python 回归（751 passed, 0 failed）与 4 视口 Playwright 终验（4/4）全部通过。
- **设计依据**：[m5-final-delivery-20270102.md](../design/m5-final-delivery-20270102.md) · [green-agent-delivery-20270102.md](../design/green-agent-delivery-20270102.md) · [green-agent-research-20270102.md](../design/green-agent-research-20270102.md)

---

## 一、M5 任务完成矩阵

| 轨道 | 模块与文件 | 核心实现与手算基准验证 | 状态 |
|---|---|---|---|
| **Track 1 (G02 绿色消费 LCA)** | `src/agent/tools/green_consumption_lca.py`、`tests/test_m5_green_consumption_lca_20270102.py` | 并行评估 `keep_or_repair`/`secondhand`/`new_high_efficiency` 年化碳排区间；二手制造隐含碳默认按 `[0.20, 0.30]` 计提严禁记 0；缺品牌 PCF 强制 `source_tier="category_average"`、`measured=False`、`is_estimated=True` 与「按品类均值估算，非品牌官方核算」；Unicode NFKC 归一化+去空白反漂绿硬护栏拦截「绝对零碳」「100％ 环保」等；14 寸笔记本基准：维修 `[30.00, 45.50]`、二手 `[36.50, 66.67]`、新品 `[69.50, 104.75]`，推荐维修年均减碳 `[24.00, 74.75]`（`dominance="strict"`）；家庭电费重叠防双算 | **29/29 通过** |
| **Track 2 (G02 低碳饮食 LCA)** | `src/agent/tools/low_carbon_diet_lca.py`、`tests/test_m5_low_carbon_diet_lca_20270102.py` | 7 大类中国家庭食材 LCA 区间 + 每周 `1 <= K <= 2` 餐并发安全限额（`WeeklyDietSwapLedger`，禁强制全素）+ 过敏原硬排除（含酱料隐藏过敏原扫描）+ 蛋白下限 `P_swap >= max(20g, 0.85 * P_orig)` + 严格减碳过滤 + 不可覆盖 `MEDICAL_DISCLAIMER` 常量（拦截「治疗/临床处方/替代药物/可治愈」与责备焦虑词）；150g 牛肉盖饭→100g 鸡肉+100g 北豆腐：单餐 `[2.80, 6.25]`、蛋白 `45.25g >= 37.61g`、2 餐周净减碳 `[5.60, 12.50]` kgCO2e | **15/15 通过** |
| **Track 3 (8/8 全量技能包上线)** | `packs/green-consumption-pack/*`、`packs/low-carbon-diet-pack/*`、`skills/{green-consumption-lca,low-carbon-diet-swap}/*`、`src/skill_market/{catalog,files,packs}.py`、`web/skills.js`、`tests/m5_final_verify_20270102.cjs` | 补齐 2 个 M5 真实 3 层原子技能（共 **27 个**全部通过 `validate_package` + 3 层 + `safety.py`）；正式上线第 7、8 号 4-Tab CoW 技能包，实现 **8/8 全部上线**（`PLANNED_ROADMAP_PACKS = ()`），8 包逐一跑通首步且禁用任一包首步失败；前端卡片落地反漂绿与不可覆盖非医学声明 | **7/7 + 4/4 视口通过** |
| **Track 4 (论文三大实验评测)** | `src/evaluation/thesis_eval_protocol.py`、`scripts/run_thesis_eval_m5_20270102.py`、`docs/operations/thesis-eval-sample-20270102.json`、`tests/test_m5_thesis_eval_protocol_20270102.py` | 协议 `m5-thesis-eval-v1`（`random_seed=42`、`dataset_sha256=19f697702c6fcfe85e73f0df514d183b19ac095330a1cfaf7b94494c4017e0d4`、`data_provenance="OFFLINE_SYNTHETIC_BENCHMARK"`）：实验一（CSR `1.0`、PDR `0.7`、NDR `1.0`、效用提升 `+0.312874`）；实验二（RR `0.805`、CAR `0.670807` 严排 `no_response`、CFR `0.54`、ITT-AR `0.54`、`quiet_hours_violation_count=0`、差异失联告警）；实验三（IPMVP 四门禁 `17/24` 核证、`verified_savings_total_kwh=675.5367`、`VSCR_households=0.708333`、`VSCR_energy=0.751861`，`unverified` 严禁计入汇总） | **12/12 通过** |

---

## 二、CE-11.1 ~ CE-11.3 收官反例验收

| 反例编号 | 精确夹具与变异断言 | 验证结果 |
|---|---|---|
| **CE-11.1** | 二手 100 kgCO2e × 20% = 20 kgCO2e、无品牌 PCF -> `category_average`、`measured=False`；变异制造分摊=0（即使运输>0）、来源改实测、结论含「绝对零碳」或全角空格「100％ 环保」经 NFKC+去空白归一化后全部硬拦截 | **通过** |
| **CE-11.2** | 同用户本周已换 1 餐、过敏原=花生、蛋白下限 20g；两条合规 20g 并发+重试仅增 1 餐（周总数=2）；变异酱料含花生、19.9g 蛋白、删/改声明一字、正文含「可治愈糖尿病」全部拒绝（违规展示 0、新增 0） | **通过** |
| **CE-11.3** | `seed=42` 双隔离空目录断网跑 2 次，3/3 实验样本成员/分子分母/未舍入指标逐项相等；改 ID 复制留出样本进训练集触发内容指纹防泄漏拒评；行为 `2/1/7` 条件坚持率 `2/3`（追加 100 未回复不变）；家庭 `100 verified / 900 unverified` 仅计 `100`（移去后返无核证样本）；8 包逐一跑通首步（成功=8）且禁用任一包首步失败 | **通过** |

---

## 三、全量 M0–M5 收官验收总览

1. **全量 Python 自动化回归**：**50 组套件，751 passed, 0 failed**
   - 48 组离线沙箱套件（`check.py`）：**709 passed, 0 failed in 52.75s**；
   - 2 组真实子进程沙箱套件（`pytest`：`test_sandbox_p0_p1_20270102.py` + `test_sandbox.py`）：**42 passed, 0 failed in 2.40s**。
2. **4 视口 Playwright 终验（`tests/m5_final_verify_20270102.cjs`）**：`1280×800`、`360×740`、`1440×900`、`390×844` **4/4 全过**（8/8 技能包全部上线、反漂绿与非医学声明全绿、零横向溢出），截图留档于 `D:/green-agent/.dev-run/m5-final-verify-20270102/`。
3. **里程碑覆盖总表**：
   - **Wave 1（M0 + 沙箱 P0/P1）**：A01–A04、C01、CE-8.1~8.4、`egress_guard.py`、`Win32JobObject`、`SandboxExecutor/DockerContainerExecutor`（诚实注明本机 Docker Desktop 未启动，实容器 `docker inspect` 待启动后复验）。
   - **Wave 2（M1 + M2）**：B01–B02、C02–C04、B04、E01、CE-9.1~9.4、「双碳政策/个人碳账户」包上线。
   - **Wave 3（M3 + M4）**：D01–D02、E02、F01–F03、G01、CE-10.1~10.4、「行为干预与三态复盘/智能家庭能源」包上线。
   - **Wave 4（M5 收官）**：G02（绿色消费/低碳饮食）、H01–H02（`m5-thesis-eval-v1` 三大实验离线套件）、CE-11.1~11.3、「绿色消费/低碳饮食」包上线（**8/8 满编 + 27/27 真实 3 层原子技能**）。
4. **H03 受管生产发布与双端只读核验（2027-01-02）**：
   - **发布基线**：实际线上运行版 `20270101-174457-f83768`（750 文件，`manifest_sha256=b6666553e2dc4c6caed3697f51db085b4a75c86eccadd63603f965189e6b955b`，完整保留十项低碳能力扩展特性）。
   - **新发布版本**：`20270102-024949-e0e598`（合并 130 个受控目标文件 + 725 个基线未变文件 = 855 文件，`manifest_sha256=e4d79da40ab8252288e812c0e9828e9d454ae6c48e9340672e228d760a8879b2`，独立常驻 `run_id=9d0c93e4e44a4db4b6f398f9ef7366d5`）。
   - **生产库热备**：发布前完成全部 **26 个** `data-prod/*.db` 只读在线热备并通过 `PRAGMA quick_check == ok`，备份目录：`D:/green-agent/data-prod/.maintenance-backups/pre-memory-20270102-024949-e0e598`。
   - **双端只读核验（`python scripts/publish_m0_m5_final_20270102.py verify`）**：`http://127.0.0.1:8001` 与 `https://greenagent.top` **28/28 探针全过**（`all_ok: true`、`http_ok: true`、`no_startup_traceback: true`、`local_ready: true`、`restarts: {server: 0, tunnel: 0}`；线上部署目录实测 `live_packs=8`、`atomic_skills=27`、`egress_guard` 环回拦截、反漂绿与 `MEDICAL_DISCLAIMER`、`m5-thesis-eval-v1` 全通；静态资源 `skills.js` / `skill-market-v2.css` / `i18n.js` / `chat-composer-v2.*` / `stream-client.js` / `codex-stream.js` SHA-256 严格一致；鉴权端点均返回 `401`）。
   - **一键回退命令**：`python scripts/publish_m0_m5_final_20270102.py rollback`（无损回滚至 `20270101-174457-f83768`，不触碰 `data-prod/`、命名隧道与 DNS）。
   - **已知限制**：宿主机 Docker Desktop 当前未运行，`DockerContainerExecutor` 实容器 `docker inspect` 仍诚实标注为「未验证（Docker Desktop 未运行）」，待宿主机启动 Docker 后补验。
