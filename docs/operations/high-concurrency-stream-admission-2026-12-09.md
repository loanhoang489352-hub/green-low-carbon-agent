# 流式高并发准入修复记录

日期：2026-12-09。对应[设计](../design/high-concurrency-stream-admission-2026-12-09.md)。

## 改动

`ChatJobStore.reserve_stream_turn` 在请求线程内原子取得账号和执行槽，流式 `spawn_run` 取得租约后才创建 OS 线程，worker 退出或启动失败时释放。`/api/runs` 开始和续写在短临界区中完成幂等运行记录与后台启动；容量满返回 429、同账号冲突返回 409，并删掉未受理的新记录。已受理的 Run 保留原事件持久化、取消和状态流程。默认配置仍为 64 HTTP 请求线程、8 个聊天执行槽、聊天 job 另可排队 16；流式 Run 当前不排队，满额明确拒绝。

## 验证

- `python -m py_compile` 三目标及发布脚本通过，目标 `git diff --check` 无空白错误。
- 隔离 `DATA_DIR` 运行 `pytest tests/test_chat_concurrency.py tests/test_stream_runs.py -q`：32/32 通过。含 48 个同时申请 4 槽的合成突发：只接收 4 个、其余 429、未创建多余 worker 线程；释放后可再进入。路由满额测试确认不留孤儿 Run，相同幂等键可重试受理。
- 这是 admission 层合成测试，不包含真实模型、地图 API、网络传输或多机负载；没有据此推算生产 QPS/P95。

## 发布与回退

当前受管 release 851 文件候选仅替换 `chat_jobs.py`、`stream_runs.py`、`routers/runs.py`，848 非目标 SHA 不变。预检通过，19 个生产 DB 备份及 quick_check；受管发布成功，新 Run `c53b8451c01f4ca2b2fcb6c0f9c77033`、回退次数 0。公网 `/api/ready` 返回 200，受管状态 running、local_ready true。回退使用 `python scripts/publish_stream_admission_20261209.py rollback`，须满足当前 Run 所有权、无活跃流和回执哈希门禁。

## 剩余容量工作

真实高并发吞吐尚未验证。下一阶段应在独立压测环境使用模拟模型与地图依赖测端到端受理 P50/P95/P99、完成率、SQLite 锁等待、内存和线程数，再用小流量真实 provider 验证其限额；确定目标并发/QPS 后才调整 worker 上限或迁移为多实例、共享队列与服务型数据库。当前 SQLite 与本机 Tunnel 不构成多机高可用。

## 用户确认 200 人目标后的第二次发布

用户明确选定 200 人同时使用。现采用 8 个固定执行 worker 与 192 个等待位，总受理上限 200；流式请求进入固定 worker 池而不创建逐请求线程。排队期间 Run 保持 `queued`，前端显示“排队等待处理”并继续轮询；worker 取得槽后转为 `running`。排队取消在开始模型调用前转 `cancelled` 并释放容量；超额 429。

隔离 `DATA_DIR` 执行 `pytest tests/test_chat_concurrency.py tests/test_stream_runs.py -q`：34/34 通过，含 200 已受理/第 201 拒绝、固定 8 worker、排队取消不触发模型。`python scripts/benchmark_stream_admission_200.py` 合成运行：200 接收、额外请求 429、8 worker、受理 P50 0.00ms/P95 0.18ms、200 全部释放；仅测进程内准入，provider 调用 0、生产流量 0。`node tests/stream_framing_20261115.cjs` 10 项通过，`node --check web/stream-client.js` 通过。Playwright UI 脚本因本机缺 `playwright` 模块未运行。

第二次受管候选 851 文件中 4 个目标变化、847 个非目标 SHA 不变，预检通过、19 私库备份/quick_check；新 Run `3db0f57c353f48ed8f165a4a29439614`，回滚 0。官网 `/api/ready` 200，受管状态 running/local_ready true，4 个目标 SHA 与 manifest 一致。回退先执行 `python scripts/publish_stream_capacity_200_20261209.py rollback`；若还需撤销第一阶段，再按第一批回执回退。

补充隔离持久链路压测：`python scripts/benchmark_durable_runs_200.py` 使用独立 SQLite、200 个合成账号和无模型 Agent，200 个 Run 全部受理，释放执行门前 192 个处于 `queued`，worker 线程 8；受理总耗时 1426ms，全部完成总耗时 10685ms，失败 0、取消 0。此时间包含本机 SQLite 及合成 Agent，不代表真实模型响应时延；生产流量和 provider 调用均为 0。

容量语义：200 是**同时已受理的账号请求**，包括等待位；不是 200 次模型并行推理。8 个长请求可能让后排等待数分钟，实际完成 P95、模型/地图限额、SQLite 写锁和 Cloudflare 链路尚未在 200 真实请求下验证。部署仍为本机单实例，设备故障会中断排队；下一阶段需要隔离全链路负载、真实供应商限额与多实例部署设计。
