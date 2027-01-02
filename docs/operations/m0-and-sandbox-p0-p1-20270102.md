# Wave 1 实施记录：M0 可信入口（A01–A04 + C01）与沙箱 P0/P1 零信任底座

- **日期**：2027-01-02
- **任务 ID**：`task_23cdf9ee8842`
- **状态**：**本地已实现并通过全量 40 组隔离回归（590 passed, 0 failed）**；未执行生产部署与 `git commit/push`。
- **设计依据**：[m0-and-sandbox-p0-p1-20270102.md](../design/m0-and-sandbox-p0-p1-20270102.md) · [green-agent-delivery-20270102.md](../design/green-agent-delivery-20270102.md) · [sandbox-audit-20270102.md](sandbox-audit-20270102.md)

---

## 一、M0 任务完成矩阵（对照 `green-agent-delivery-20270102.md`）

| 任务 ID | 任务名称 | 实现摘要与关键证据 | 状态 |
|---|---|---|---|
| **A01** | 权限与候选契约 | 修复 `DEFAULT_SKILL_SPECS` 旧工具名漂移（`energy_action_tracker`→`action_tracker`、`carbon_footprint`→`carbon_footprint_query`、移除 `policy_knowledge` 无效 `policy_query`），新增 `skill_contract_checker` 与命名空间校验；`skill_router.py`、`tool_dispatcher.py`、`skill_orchestrator.py` 全链路收口，显式空集合 `[]`/`set()` 与空交集严格 fail-closed（`candidates=[]`、`handler_calls=0`，禁止 `discover_tools`/兜底重开） | **本地已验证** |
| **A02** | 阻断跨年误用（2027 政策时效） | 新增版本化 `SUBSIDY_POLICY_RULES`（2026 历史回放 + 2027 规则含国补燃气热水器 15%/500 元上限）与 `policy_validity_checker` 并接入 `scripts/mcp_green_domain_server.py`；严格按 `Asia/Shanghai (+08:00)` 跨年切分与三态标注（`待核验` / `已过期` / `需满足地区条件`），禁用「必得」「必领」，过期/未核验项不计入确定收益（`certain_subsidy_cny=0.0`） | **本地已验证** |
| **A03** | 原子技能与编排包对账 | 补齐 `green-policy-audit-pack` 4 个政策原子技能 3 层包（`policy-query-rewriter`、`policy-3way-rrf-retriever`、`policy-neo4j-ontology-reasoner`、`policy-boundary-evidence-gate`），实现三大编排包 **17/17 步骤 100% 对应真实 3 层包**（`validate_package` + 三层规范 + `safety.py` 0 违规），验证用户 CoW 覆盖永不提升平台权限或启用脚本 | **本地已验证** |
| **A04** | 授权与证据公共字段 | 统一 `confirmation.py` 与 `delegation.py` 具名权限枚举 `PermissionMode`（`ECHO_ONLY`/`SUGGEST_ONLY`/`CONFIRM_BEFORE_WRITE`/`AUTO_WRITE`），禁止原始整数 `3` 跨模块混传；`ECHO_ONLY` 或权限读取失败即使 `confirmed=True` 仍禁止写入；新增内容绑定 `ConfirmationContract`（绑定 `session_id`/`user_id`/`purpose`/`action`/`payload_digest`/`object_version`/`idempotency_key`/`expires_at`/`withdrawn_at`），改金额/目标/账号立即失效 | **本地已验证** |
| **C01** | 版本化电力排放因子 | `config/carbon_factors.json` 新增不可变 `electricity_versions`（2023 原版 `0.5306`、2023 回算版 `0.5302`、2024 公布版 `0.5089`，以及严格分列的 `2024_lifecycle_v1` `CO2e`）；`src/carbon/accounting.py` 新增 `resolve_factor`、`compare_factor_versions`、`FactorReceipt` 与 `VersionedEmissionLedger`，100 度 2023 两版差额精确为 `0.04 kg CO2`，回执绑定 `factor_version`/`factor_value`/`source`（生态环境部）/`version_history_note`（`0.5306 -> 0.5302 -> 0.5089`），历史账单永不漂移 | **本地已验证** |
| **Track 4** | M1/M2 基础契约预备 | 新增 `src/agent/energy/baseline_contracts.py`：`BillPeriod` + `compare_bill_periods`（310/31 vs 280/28 -> `total_delta_kwh=-30`、`daily_delta_kwh=0`、`comparison_status="descriptive_only"`、`saving_estimate=None`）；`PlannedOpportunity`（6 态互斥）+ `compute_adherence_metrics`（7 样例 `full_adherence_rate=2/7`、原鼓励指标 `3/4`、含 `完整执行 ✓`/`部分执行 ◐`/`未回复 ○` 及公式说明）；`ActivityEvidence` 与 `Claim` Schema | **本地已验证** |

---

## 二、沙箱 P0 / P1 实测结果与 CE-8.1~8.4 反例验收

| 编号 | 验收项 | 实测结果 |
|---|---|---|
| **CE-8.1** | 预热缓存后任一授权层置空 `[]`；双委托 `(只读,可写)/(可写,只读)` 交集；选中与执行间撤权防旧回执重放 | **全部通过**（`candidates=[]`、`DENY`、`handler_calls=0`、`writes=0`） |
| **CE-8.2** | 2023 年 1000 kWh 原账单（`530.6`）并发导入回算版/2024 版不变；同幂等键重试两次仅增 1 条（`530.2`）；`2026-12-31T23:59:59+08:00` 缓存补贴次日 `00:00:00` 与 `2027-01-02` 判 `EXPIRED` | **全部通过**（`eligible=False`、`certain_subsidy_cny=0.0`、`new_policy_eligibility="UNKNOWN"`） |
| **CE-8.3** | 纯离线桩验证 DNS 重绑定、整数 IP `2130706433`、八进制 `0177.0.0.1`、`[::ffff:127.0.0.1]`、302 跳转至 `169.254.169.254` / `127.0.0.1:8001`、`file:///fixture` | **全部通过**（`forbidden_dial_attempts=0`、`file_reads=0`；正常公网桩放行） |
| **CE-8.4** | MCP 与 `run_sandboxed` 真实子进程 + 独立进程组孙进程退出/超时后 2s 内 `live_descendants=0` 且旁路进程存活；`DockerContainerExecutor` 删除 5 项安全基线或注入 `--privileged`/`--cap-add`/`pids=-1`/`.env` 挂载均硬拒绝且 `create=start=host_fallback=0` | **全部通过**（42/42）；**诚实声明**：本机 Docker Desktop 守护进程当前未启动（`is_docker_available()==False`），未强行拉起宿主服务，因此实容器 `docker inspect` 标注为「**未验证（Docker Desktop 未运行）**」 |

---

## 三、全量自动化测试统计

1. **离线沙箱全量回归（38 组套件，经 `check.py` 审计钩子隔离运行）**：
   - 覆盖全部既有 31 组套件 + `test_m0_permissions_and_auth_20270102` + `test_m0_policy_factors_and_schemas_20270102` + `test_confirmation` + `test_tool_permission` + `test_energy_emission_factors` + `test_carbon_accounting` + `test_carbon_tools_accounting`。
   - 结果：**548 passed, 0 failed in 164.45s**（同时修复了 `test_memory_deletion_and_experience_20270101.py` 中写死 `2027-01-02T00:00:00Z` 导致的跨日时间漂移夹具）。
2. **真实子进程沙箱与 MCP 作业对象回归（2 组套件）**：
   - 命令：`$env:PYTHONPATH="D:/green-agent/src"; python -m pytest tests/test_sandbox_p0_p1_20270102.py tests/test_sandbox.py -q`
   - 结果：**42 passed, 0 failed in 4.59s**。
3. **合计**：**40 组套件，590 passed, 0 failed**。

---

## 四、修改与新增文件清单

- **新增文件（16 份）**：
  - `docs/design/m0-and-sandbox-p0-p1-20270102.md`
  - `docs/operations/m0-and-sandbox-p0-p1-20270102.md`
  - `src/utils/egress_guard.py`、`src/utils/sandbox_docker.py`
  - `src/agent/energy/baseline_contracts.py`
  - `skills/policy-query-rewriter/{SKILL.md,references/query-rewrite-rules.md}`
  - `skills/policy-3way-rrf-retriever/{SKILL.md,references/rrf-retrieval-contract.md}`
  - `skills/policy-neo4j-ontology-reasoner/{SKILL.md,references/ontology-multihop-rules.md}`
  - `skills/policy-boundary-evidence-gate/{SKILL.md,references/boundary-abstention-gate.md}`
  - `tests/test_m0_permissions_and_auth_20270102.py`、`tests/test_m0_policy_factors_and_schemas_20270102.py`、`tests/test_sandbox_p0_p1_20270102.py`
- **修改文件（14 份）**：
  - Track 1：`src/agent/skill_router.py`、`src/agent/tool_dispatcher.py`、`src/agent/skill_orchestrator.py`、`src/agent/confirmation.py`、`src/agent/energy/delegation.py`
  - Track 2：`src/agent/energy/policies.py`、`scripts/mcp_green_domain_server.py`、`config/carbon_factors.json`、`src/carbon/accounting.py`
  - Track 3：`src/utils/sandbox.py`、`src/mcp/client.py`、`src/agent/sandbox_runtime.py`
  - A03 & 回归：`src/skill_market/catalog.py`、`src/skill_market/files.py`、`tests/test_pack_editable_atomic_skills_20270101.py`、`tests/test_memory_deletion_and_experience_20270101.py`、`docs/PROJECT_MEMORY.md`

---

## 五、下一波 M1 / M2 启动就绪说明

- **M1（B01 账期校对 + B02 两期账单对照 + B03 家庭节能复盘前端）** 已具备冻结契约：`BillPeriod`、`compare_bill_periods`、`FactorReceipt` 与 `ConfirmationContract` 均已就位，可直接基于 `src/agent/energy/baseline_contracts.py` 与 `src/carbon/accounting.py` 接入 `bill_and_label_ocr.py`、`energy_bill_compare.py` 与 `web/energy.html`（并落地八大技能包渐进预告展示）。
- **M2（C02 账本证据与版本关系 + C03 个人碳账户 + C04 地方凭证关联 + B04 基线估算）** 已具备 `ActivityEvidence`、`Claim`、`VersionedEmissionLedger` 与行为坚持率三态 `PlannedOpportunity` 接口契约，可直接对接 `src/user_profile/persistence.py` 增量迁移与去重核算。
- 若需完成 P1 Docker 实容器 `docker inspect` 验收，待群主批准启动本机 Docker Desktop 后即可一行切换 `GREEN_AGENT_SANDBOX_BACKEND=docker` 复验。
