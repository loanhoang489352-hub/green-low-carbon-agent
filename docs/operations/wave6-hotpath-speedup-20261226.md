# Wave 6 实施与发布记录：热路径并行取证与死依赖熔断（2026-12-26）

- **设计依据**：`docs/design/wave6-hotpath-speedup-20261226.md`
- **发布版本**：`20261226-114637-5ebe19`（基线 `20261226-113209-6c70ce`）
- **Manifest SHA256**：`4346f19abf64c39fa74b458f4071ce286029cc2292e4dfee96fdca0990d12c1e`（686 files，3 targets，683 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（3 个受控发布目标文件）

1. **`src/knowledge/neo4j_projection.py`**：
   - 新增 180s 连接不可达熔断冷却（`_NEO4J_UNREACHABLE_UNTIL`）与 300s 内存读缓存（`_GRAPH_TTL_CACHE`，上限 128），仅作用于默认客户端（不影响测试注入 `client`），将未启动/不可达 Neo4j 时的每轮 3,000ms 阻塞压至 `< 1ms`。
2. **`src/agent/energy/jev_ranker.py`**：
   - 新增模块级 Keep-Alive `httpx.Client` 复用（避免每轮重复 TLS 握手）与连续 3 次 HTTP 403 自动熔断冷却 15 分钟（对齐用户拍板 D1=A，不改任何排序权重/阈值）。
3. **`src/agent/loop/loop.py`**：
   - 为 `CentralLoop.gather()` 的 `rules` 模式增加可选并行只读预取（`GREEN_AGENT_LOOP_PARALLEL_GATHER=on` 启用，默认保持严格顺序以兼容既有顺序契约测试）。

## 2. 隔离验证结果（`REAL_SERVICE_TECH`）

- Wave 6（`20261226-114637-5ebe19`）：7 组核心回归测试全部通过（`7.23s`，0 失败）；20/20 线上探针 `all_ok: true`，`restarts: {server: 0, tunnel: 0}`。
- Wave 6r2 单文件热修复（`20261226-115753-be6a3c`，`manifest_sha256=539969d7258263df3865592fdaeaad21341f6b8b041e639c1cf4d8d5b5cb4705`）：将 `energy_plan_report.html` 在线打卡路径修正为实际路由 `/api/behavior/quick-checkin`（`level: full/partial`），`wave5_unit` + `expert_energy_report_1220.cjs` 全绿。

## 3. 真实生产前后遥测与 Chrome 实机留痕（`REAL_SERVICE_TECH`，脱敏）

| 指标 | 优化前基线（`data-prod`） | Wave 1–6 优化后实测（`sr_TiBOSbcKY` / `sr_AHkwEIXAg` / `sr_FJRoayAxx`） | 实测变化 |
|---|---:|---:|---|
| RAG 知识检索耗时 | `42,670 ms`（P50） | **`126 ms`**（`sr_TiBOSbcKY`）/ `1,488 ms`（首轮） | **提速 28×–338×** |
| Neo4j 低碳知识图谱查询 | `2,965 ms`（`sr_Nr7_6UE-J`） | **`43 ms`**（`sr_TiBOSbcKY`） | **提速 69×** |
| 知识问答端到端耗时 | `25.67s – 49.75s` | **`10.23s – 11.38s`** | **提速 2.5×–4.5×** |
| 家庭节能方案确认 | `45.27s`（冷态初版） | **`1.12s`**（`sr_FJRoayAxx` 确认生成） | **极速响应** |
| Chrome 实机主对话报错 | Wave 1 曾见 2 次 502 | **0 JS 报错 / 0 警告 / 0 5xx**；报告页 `/api/behavior/barrier-rescue` **HTTP 200**（0 CSP 拦截） | 稳定性闭环 |

> 录屏证据已留存于对话产物 `recording_21.mp4`、`recording_22.mp4`–`recording_25.mp4`。以上均为 `REAL_SERVICE_TECH` 技术实测，不替代自然人长期行为或实测碳减排。
