# Wave 6 设计方案：热路径并行取证与死依赖熔断（2026-12-26）

## 1. 目标与生产实测依据

对 `data-prod/stream_runs.db` 最近 6 轮真实线上会话进行逐步骤耗时剖析（只读脱敏）发现：
- Wave 1 已将 RAG 知识检索从 `42.67s` 压至 `0.60s`（`sr_Nr7_6UE-J`），但仍残留 3 处确定性热路径延迟黑洞：
  1. **`knowledge/neo4j_projection.py`（`+2,965ms/轮`）**：`retrieve_graph_knowledge` 每次遇到本体词均以 `timeout=3.0s` 同步连接本地 Neo4j HTTP，无不可达熔断与查询缓存，导致每轮知识问答白等 3 秒。
  2. **`agent/energy/jev_ranker.py`（`+6–7s/轮`）**：每轮新建 `httpx.Client` 重复 TLS 握手，且未接入 403/不可达熔断冷却与连接复用。
  3. **`agent/loop/loop.py`（串行取证）**：在 `rules` 模式（Wave 1 D2=A 默认）下，`CentralLoop.gather()` 对多个独立只读可选取证动作（`wiki.read`、`graph.read`、`memory.recall`）逐个串行执行，总耗时为各源之和而非最大值。

## 2. 改动范围（严格限定 3 个核心后端文件）

1. **`src/knowledge/neo4j_projection.py`**：
   - 当 `client is None`（默认生产客户端，绝不影响测试注入的 `client`）时，新增 **180s 连接不可达熔断冷却**（`_NEO4J_UNREACHABLE_UNTIL`）与 **300s 内存查询 TTL 缓存**（`_GRAPH_TTL_CACHE`，容量上限 128）。首次连接异常后冷却期内 `< 1ms` 返回 `status='unavailable'`，彻底消除每轮 3s 死等。
2. **`src/agent/energy/jev_ranker.py`**：
   - 新增模块级 Keep-Alive `httpx.Client` 复用（仅当 `transport is None`）+ **HTTP 403 连续 3 次 15 分钟熔断冷却**（对齐用户已批准的 D1=A 策略，不改动任何排序权重、阈值或评分模型）。
3. **`src/agent/loop/loop.py`**：
   - 在 `CentralLoop.gather()` 中，当 `self.decider is None`（确定性 `rules` 模式）且存在 ≥2 个无依赖（`not item.after_empty`）的只读可选动作时，先使用 `ThreadPoolExecutor(max_workers=min(4, len(batch)))` 并发预取适配器结果，再严格按原始 `selected` 顺序落盘 `evidence`/`outcomes`/`trace`/`ledger`，保证 100% 契约与顺序兼容。

## 3. 验证与回退

- 隔离验证：`tests/test_wave6_hotpath_20261226.py` + `tests/test_central_loop_20261213.py` + `tests/test_neo4j_projection*` + `tests/test_energy_jev_ranker*` + Wave 1–5 全部回归测试。
- 受管发布：`scripts/publish_wave6_1226.py`（基线 `20261226-113209-6c70ce`，支持一键 `rollback`）。
- 线上实测：通过 Chrome 实测代理在 `https://greenagent.top` 复测真实端到端耗时与 0 报错，并留存脱敏前后对比数据。
