# Wave 1 设计方案：M0 可信入口（A01–A04 + C01）与沙箱 P0/P1 零信任底座

- **日期**：2027-01-02
- **依据**：[green-agent-delivery-20270102.md](green-agent-delivery-20270102.md)、[sandbox-audit-20270102.md](../operations/sandbox-audit-20270102.md)
- **范围**：本地实现与全量隔离回归验收（不执行生产部署与 `git push`）。

## 1. 并行轨道与独占文件边界

| 轨道 | 负责模块与目标 | 独占文件集合 |
|---|---|---|
| Track 1 (A01 + A04) | 修复合法工具遗漏初始候选、空权限集合 fail-closed 禁回退、统一 `confirmation.py` 与 `delegation.py` 具名权限与内容绑定确认契约 | `src/agent/skill_router.py`, `src/agent/tool_dispatcher.py`, `src/agent/skill_orchestrator.py`, `src/agent/confirmation.py`, `src/agent/energy/delegation.py`, `tests/test_m0_permissions_and_auth_20270102.py` |
| Track 2 (A02 + C01 + Track 4) | 2027 年家电补贴时效校验 `policy_validity_checker`、不可变版本化电力排放因子 `resolve_factor`（2023 原版 `0.5306`/回算版 `0.5302`/2024 版 `0.5089`）、行为三态 `PlannedOpportunity` 与 `BillPeriod`/`ActivityEvidence`/`Claim` 基础契约 | `src/agent/energy/policies.py`, `scripts/mcp_green_domain_server.py`, `config/carbon_factors.json`, `src/carbon/accounting.py`, `src/agent/energy/baseline_contracts.py`, `tests/test_m0_policy_factors_and_schemas_20270102.py` |
| Track 3 (Sandbox P0 + P1) | MCP stdio 子进程绑定 Win32 Job Object（CPU/进程数上限与退出零僵尸）、`egress_guard.py` DNS 解析后硬拦截私网/环回/元数据/`file://`、`.env`/`data-prod/` 路径收紧与 `SandboxExecutor` (`LocalJobExecutor` + `DockerContainerExecutor`) | `src/utils/egress_guard.py`, `src/utils/sandbox.py`, `src/utils/sandbox_docker.py`, `src/mcp/client.py`, `src/agent/sandbox_runtime.py`, `tests/test_sandbox_p0_p1_20270102.py` |
| Track A03 (主集成) | 补齐 `green-policy-audit-pack` 4 个政策原子技能 3 层包（17/17 步骤全对账）、验证用户 CoW 覆盖不提权、最终集成与全量 460+ 隔离回归 | `skills/policy-query-rewriter/`, `skills/policy-3way-rrf-retriever/`, `skills/policy-neo4j-ontology-reasoner/`, `skills/policy-boundary-evidence-gate/`, `src/skill_market/catalog.py`, `src/skill_market/files.py` |

## 2. 核心安全与验收红线

1. **空权限集合 / 空交集**：任何阶段显式传入空允许集合（`set()` / `[]`）必须严格 fail-closed（零候选工具、零调度调用、禁止 `discover_tools` 或兜底重开）。
2. **具名权限与内容绑定**：禁止跨模块透传原始数字 `3`；家庭 `ECHO_ONLY` 或权限读取失败一律禁止写入，即使已确认；修改金额/目标/账号后旧确认摘要立即失效。
3. **跨年政策与版本因子**：过期 2026 规则或待核资格不得计入确定收益；2023 两版电力因子 100 度差额严格为 `0.04 kg CO2`，历史账单按绑定 `factor_version` 可完整复现，`CO2` 与 `CO2e` 分列。
4. **沙箱 P0/P1**：`egress_guard` 100% 拦截 `127.0.0.0/8`、RFC1918 私网、`169.254.169.254`、IPv6 loopback/ULA 与 `file://`；MCP 子进程退出 0 僵尸；Docker 容器命令强制 `--network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --user 65534:65534 --cpus=1 --memory=256m --pids-limit=64 --tmpfs /tmp:rw,noexec,nosuid,size=64m`。
