# 上下文与多轮衔接针对性优化 · 实施与上线记录（2026-12-23）

设计依据：[context-dialogue-optimization-20261223.md](../design/context-dialogue-optimization-20261223.md)

## 状态
- 设计：已完成。
- 实现：已完成（20 个文件，基于线上基线 `20261222-013110-1b2f34`，含 `experience1222` 的 13 个文件）。
- 隔离验证：已通过（候选 `20261223-161440-e07da6`）：primary 1625、related 137、company(AGENT_COMPANY=on) 315 项 Python 测试全绿；28 组 Node/Playwright UI 套件全绿。
- 部署：已切流上线至 `20261223-161440-e07da6`（`manifest_sha256=fd5f9fe657ed3cb3d2d8bfc0eb3114c49ac7bdafb93249855c421d267407aa51`，现行 `run_id=a5e14793d7c9496b88d16f825f6dd283`）；切流前已完成 24 个 SQLite 数据库在线热备（`data-prod/.maintenance-backups/pre-memory-20261223-161440-e07da6`，`PRAGMA quick_check=ok`）。
- 线上核验：已通过（`python scripts/publish_context1223.py verify`，2026-12-24 08:54 CST）：本地 `http://127.0.0.1:8001` 与公网 `https://greenagent.top` 全部 18/18 项检查 `all_ok=true`（首页、`/api/ready`、`travel-map.js?v=20261223.1`、`stream-client.js?v=20261222.2`、`company-panel.js/css` 严格 SHA256 一致，`/api/conversations`、`/api/notes`、`/api/runs/lookup` 均返回 `401` 鉴权守卫），`status=running`，`local_ready=true`，`restarts={server:0, tunnel:0}`，回执见 `.dev-run/context1223/verification.json`。

## 实际改动
| 缺陷 | 改动 |
|---|---|
| F1 过早折叠 | `context_compactor.py`：默认 `keep_turns=6` 时按 4800 token 预算自适应保留至多 16 轮原文；显式小窗口契约不变 |
| F2 节能补数退出死锁 | `energy/intake.py` 扩展跳过口令；`state_machine.py` 承接“按现有信息使用方案” |
| F3 路线后续接 | `travel/state.py` 否定交通方式续接；`state_machine.py` 路线→多日游转场 |
| F4 同会话重问 | `intake.py:inherit_same_city_session_slots` + `task_context.py`，仅继承用户显式公开槽位，不跨城/跨会话/不继承定位 |
| F5 风格改选 | `styles.py`/`itinerary.py` 新增 `set_trip_style`；`handler.py` 提示全量天数（`parse_proposal` 保持部分天容错契约） |
| F6 快照超限 | `presentation.py`：超 512 KiB 时无损去除与 `geometry_segments` 等价的 `polyline`，读取端 `rehydrate_presentation` 还原；`travel-map.js` 兼容 |
| F7 Tier-0 恒空 | `codex_memory.py`：里程碑含公开城市/天数/方式，`_prompt_summary` 纳入近期里程碑 |
| F8 | 合并 `experience1222` |

线上实测（只读）：`a087199e` T12 快照 776,648 B → 去重后 455,131 B（< 524,288 B）。

## 测试过程中的修正
- `parse_proposal` 强制全天覆盖破坏 Loop 6 部分天容错契约，已撤回。
- 默认小窗口（`keep_turns<6`）被自适应误扩，已限定仅 `keep_turns==6` 扩展。
- 规则链覆盖 Demand 自带 `rule` 的问题，已改为仅在空时赋值。

## 限制与未完成
- 未改动 Jev 配置/阈值与检索排序权重；未触碰论文。
- 行为收益（用户体感改善）尚无实测，仅技术验证；缺天提案无自动重试修复，仅在提示中约束。
- 沙箱内 `public_server status` 不可靠，以进程外探针为准。

## 回退
`python scripts/publish_context1223.py rollback`（切回 `20261222-013110-1b2f34`）。
