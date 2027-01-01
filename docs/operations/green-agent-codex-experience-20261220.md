# Codex 体验借鉴：Green Agent 工作记录与交接（2026-12-20）

## 目标与入口
用户要求先直接体验 Codex 和 Green Agent，以可见效果推导实现；先写方案再开发，并持续留痕供其他智能体查阅。详细观察、方案与阶段记录见 [设计文档](../design/green-agent-codex-experience-20261220.md)，尤其第 8–11 节。仅参考当日 Codex 对话；不要把界面观察当作 Codex 内部实现事实。

## 已完成（本地工作树，未部署）
- Jev trace：`src/agent/routing/jev.py` 的 diagnostics 增加 `executed`，表示尝试远程调用而非服务端已收到；`router.py` 保留旧 status 并传递诊断。`web/index.html` 区分已执行未采纳、前置跳过、响应异常和运行/错误态，公开详情使用白名单；有公开 JSON 而无 summary 时不再声称没有详情。
- 停止：本地停止保留部分回答并说明服务端执行状态未确认。`web/stream-client.js` 的创建响应延迟时，等待方可退出；若后来获得 stream_id 则尽力取消。未获得 ID 或取消失败仍不证明后台终止。
- Markdown：`web/index.html` 的 formatter 保留空行分隔的有序列表块起始编号；测试了静态格式化及与 `codex-stream.js` 流式格式化函数的组合。设计文档记录了方案和本阶段取舍。

## 验证记录
- `python -m pytest tests/test_trace_profile_jev.py -q`：21 passed；含真实 Jev propose → Router → Trace → StreamRunStore 的模拟响应持久化测试（低置信度、畸形响应）。`python -m pytest tests/test_stream_runs.py -q`：25 passed，假 agent 和临时存储。
- `node tests/stream_cancel_race.cjs`：PASS；`node tests/stream_framing_20261115.cjs`：10 项 PASS。`node tests/chat_trace_ui_regression.cjs`、`node tests/chat_stop_ui_regression.cjs`、`node tests/chat_markdown_ui_regression.cjs`：PASS。trace 测试包括生产分块 SSE parser → appendLiveTrace → UI 的合成事件回放。
- Chrome 本地 file:// 用生产函数做过合成 trace DOM、停止提示和列表编号检查；API 未连接。上述不是浏览器与真实服务端端到端验证，也不证明线上版本已更新。

## 未完成与下一步
1. 先核对工作树、方案和已有差异，保护其他未提交 M/U 工作，不将整个 diff 归因于本次；整理 `web/stream-client.js` 创建/取消 helper 的可读性并保持回归。
2. 在隔离环境验证真实浏览器 → 服务端创建、停止、延迟创建响应及终态/重连链路，记录操作、事件和结果。不要把本地 abort 或 cancel 请求发出当作服务端终止确认。
3. 设计并测试客户端幂等键查询/取消、超时与终态确认，按设计文档优先级推进。线上家庭节电样本只观察一次（总耗时 117.84 秒），不能据此判断常态性能；编号问题的原始响应与线上版本尚未核对。
4. 每次继续开发更新本记录和项目索引，明确改动、测试命令及结果、部署状态、限制和下一步；不要包含密钥或用户私密数据。
## 2026-12-20 取消路由验证补充

新增 `tests/test_stream_runs.py::test_cancel_route_acknowledges_request_not_completion`，用隔离 store 和模拟 handler 直接调用生产取消路由。响应为 `cancelling`，事件置位，但存储状态仍为 `queued`；确认接收请求不等于工作终止。

验证：`python -m pytest tests/test_stream_runs.py::test_cancel_route_acknowledges_request_not_completion -q`，1 passed in 2.74s。

边界：未通过真实 HTTP、浏览器或运行中的 worker 端到端验证，也未部署。下一步在隔离环境覆盖创建响应延迟、取消请求到达和 worker 最终状态；不能仅凭 `cancelling` 宣称已停止。

补充回归：`python -m pytest tests/test_stream_runs.py -q`，26 passed in 4.69s。

## 2026-12-20 取消请求与工作线程的隔离联动验证

在 `tests/test_stream_runs.py` 增加运行中取消测试：隔离存储和假 Agent 先输出部分文本并暂停；直接调用生产取消路由后确认响应为 `cancelling`、取消标志已设置，但运行记录仍为 `running`。恢复 Agent 后，下一次增量触发取消；记录变为 `cancelled`，保留 `partial`，事件流末尾为 `error/CANCELLED`，不输出后续增量或成功 `result`。

验证：`python -m pytest tests/test_stream_runs.py -q`，27 passed in 5.93s。测试使用临时数据库、模拟 handler 和假 Agent；不是通过真实 HTTP、浏览器或真实模型的端到端验证，也未部署。`cancelling` 仅表示请求已接受，不能据此断言服务端已停止；长时间无增量或阻塞调用的取消响应仍需单独验证。

下一步：在隔离环境覆盖浏览器停止→创建响应延迟→取消请求→终态查询的链路，并评估无增量或阻塞期间的取消边界；继续保留未确认状态提示。不要重置工作树已有修改。目前客户端未等待或查询终态；应先设计机制，勿将该链路视为已实现。

后续扩展该测试直接调用生产 GET 运行快照路由，终态返回 `cancelled` 和 `partial`。单测重跑 `python -m pytest tests/test_stream_runs.py::test_cancel_route_stops_running_worker_at_next_delta -q`：1 passed in 2.35s。GET 仍使用模拟 handler，并非实际网络请求；客户端终态确认尚未实现。

## 2026-12-20 已知 ID 的有界快照查询（未接入 UI）

`web/stream-client.js` 新增 `StreamRun.waitForTerminal`，捕获当前 stream_id，以独立于接收 abort 的 GET 查询快照。
默认最多 10 次、500ms 间隔、5 秒期限。匹配 ID 且为 cancelled/completed/failed/interrupted 才返回快照，其余返回 null。
POST 回执不参与终态推断。当前无调用点；停止 UI 仍显示未确认，迟到 ID 的终态确认未接入。

`node tests/stream_terminal_snapshot.cjs`：先因方法不存在红灯，随后 PASS。
`node tests/stream_cancel_race.cjs`：3 项 PASS；`node tests/stream_framing_20261115.cjs`：10 项 PASS。
尚未接入停止 UI、迟到 ID 的终态确认或浏览器到服务端端到端；未部署。下一步先补 UI 归属和竞态回归，再接入确认结果，超时仍显示未确认。

## 2026-12-20 收尾：停止确认接入（本地）
上节“未接入 UI”已被本节更新：`web/index.html` 停止分支保留原部分文本和消息节点，异步调用 `waitForTerminal`。仅对同一对话、仍连接的原节点且身份/会话未变化时应用快照；`cancelled/completed/failed/interrupted` 分别提示，未知或未确认仍保留原提示。`addMessage` 返回消息节点。
验证：`node tests/chat_stop_ui_regression.cjs` 三项 PASS，覆盖生产停止片段的模拟快照、对话/身份变更、节点移除及运行态；非浏览器到服务端端到端。之前的快照、取消竞态及 framing 测试见上节。本次未部署、未全量测试。
后续：验证真实浏览器与服务端的停止、完成竞态、断网及刷新恢复；迟到创建 ID 的终态确认及恢复路径尚未接入。保留未确认提示，不以 POST 回执推断终态；保留现有工作树改动。
## 2026-12-20 续接 P0，迟到 ID、停止与恢复
依据 [设计第 13 节](../design/green-agent-codex-experience-20261220.md)。先检查 git status、交接末节和实际 release。已有大量未提交文件，未重置、暂存或整树发布。备份在 .dev-run/stop1220/before。原线上版本 20261220-041202-f48e1b，清单 SHA256 28e7a313a383337a436023ea759020b6772e01d5a8765958512549eef01532f7。核对存储 STATUS_DONE 实值 done，先前模拟仅用 completed，已兼容两者。

- web/stream-client.js 复用创建与续写的迟到清理，创建子任务前移除父 ID，按子键 continue:<父 ID> 查询。同一次停止按 ID 去重，独立限时 POST，10 次以内、总计约 5 秒的快照确认。lookup 单次最多等 1 秒以便处理随后返回的创建 ID。超时不撤销迟到清理。src/server/routers/runs.py 和 src/server/stream_runs.py 增加登录用户与幂等键联合查询，只返回 ID，使用原唯一索引和准入锁。未改库结构。
- web/index.html 普通停止和接续停止共用原节点更新逻辑，检查身份、会话和历史请求版本。接续显示停止键。标签页沿用 30 分钟恢复窗口，记录停止意图和标识，不缓存正文。刷新仍在窗口内会再次尽力取消并读快照，终态允许续写时保留入口。没有快照则保持未确认。此前 Jev 诊断、列表编号与停止部分回答一并纳入候选。
- 本地工作树 python -m pytest tests/test_stream_runs.py tests/test_trace_profile_jev.py -q --tb=short 共 49 通过。tests/test_stop_browser_1220.py 分组 4+2+1 通过。首次等待资源计时超时，HTTP 日志已显示 POST 和随后查询，改为监听 HTTP 状态及在 handler 记录回执，避免等待浏览器未消费的响应体。续写测试夹具初始在 queued 写 delta 被存储守卫拒绝，改为先转 running，再写部分文本。
- 浏览器实验为 Playwright Chromium、回环随机端口、RoutedRequestHandler、生产 runs 路由和 worker、临时 SQLite。身份、会话所有权、模型及外围 API 使用测试替身。分别观察正常停止后刷新、创建响应丢失并由 lookup 找回、cancel 已接收但最终 done、刷新后接续运行再停止、续写子 ID 迟到、快照 GET 断网超过 5 秒后重载恢复、普通 ID 迟到且 lookup 失败。检查回执 cancelling 时仍 running，解除假 Agent 阻塞后以最终快照和界面文本核对，创建不重复。网络异常为指定请求故障注入，不代表真实公网断网或供应商取消。

### 受管上线与证据（更新此前未部署状态）
- python scripts/publish_stop_1220.py build 以原 release 为基线生成 20261220-083453-0ee0b1，清单 SHA256 386d88347121c74c1157d721541834545ccd2941b3250c2dd106ef71c83e7dcf。665 文件中 659 不变，6 个目标见发布脚本 FILES。未带入其余工作树修改。编译有原有 tracker.py finally 返回警告。
- .dev-run/stop1220 下 check.py 复制候选、比对清单文件、使用空 .env、独立 DATA_DIR、LLM_MOCK=true、JEV_ROUTING_MODE=off。首次 GBK 读清单失败，改用 python -X utf8 .dev-run/stop1220/check.py。python -m pytest 按[验证记录](../research/stop1220/checks.json) tests 列表 -q --tb=short --timeout=45 共 75 通过（含上述 7 条浏览器 HTTP 链路）。node 按 scripts 列表运行 10 套均通过。旧 admission VM 缺 AbortController，补入标准全局；Edge 沙箱启动拒绝后使用临时实例复跑。两项旧脚本在原版与候选均失败，分别是刷新期望 null 实得 new-1 和 summary 命中 2 个节点。按设计第 13 节调整历史夹具、刷新归属断言和面板直接子元素定位，python -X utf8 .dev-run/stop1220/recheck.py 核对副本后复跑两项通过，合并结果。未跑全仓套件。
- python scripts/publish_stop_1220.py preflight、apply、verify 均通过。检查原指针与 SHA、运行身份、活跃任务，备份并 quick_check 24 库，受管切换。回退命令 python scripts/publish_stop_1220.py rollback，核对 previous.json 与当前指针后回到 20261220-041202-f48e1b。没有迁移表结构。
- [10 项线上检查](../research/stop1220/verification.json) 本机 8001 和 greenagent.top 首页实际内联字节、stream-client.js 与候选一致，ready 200，匿名 POST lookup 和 GET 快照 401，服务与隧道重启计数均 0。python -X utf8 .dev-run/stop1220/guest.py [访客浏览器](../research/stop1220/guest.json) 两入口各 390/1280 宽度核对首页 SHA、输入框可见、停止文案函数、列表 start 和客户端方法。
- 边界与下一步：线上未登录发消息，未调用真实模型，尚无公网带身份的完整取消与接续实测。停止为协作式，阻塞期间可能继续运行；关闭标签页、无法取回 ID 或快照超时均无终止保证。页面刷新仅在同一标签页仍有有效恢复记录时再查。后续可用获准的隔离在线账号与真实服务预算测量长阻塞取消时延及恢复成功率。旧家庭节电单次 117.84 秒不能外推；原始列表样本根因、自然使用和减排成效均未验证。

## 第 14 节实施记录（2026-12-20）

接续 [原设计](../design/green-agent-codex-experience-20261220.md) 和 [同窗口恢复策略](../design/memory-session-link-20261219.md)。基线 20261220-083453-0ee0b1。git status --short 有 708 行，选定的 7 个已有产品文件逐一对比现网 SHA 一致，另增两个静态资源。原件和修改的旧测试在 .dev-run/steps1220/before。没有 reset、暂存、修改生产资料或替换整棵工作树。

### 存量运行观测

在项目根执行 python docs/research/steps1220/timing.py。使用 SQLite mode=ro 单次读事务，2026-12-20 08:46 UTC。仅保存[汇总](../research/steps1220/timing.json)和[脚本](../research/steps1220/timing.py)，不取出提问、回答或账号。全库可见 404 条，401 done、3 failed（0.74%）。以创建到首个 running 事件近似排队，创建到第一条 delta 计服务端首段，创建到 finished_at 计成功终态。按运行与步骤 ID 取正 duration_ms 的最大记录去重。分位数为升序第 ceil(n × p) 项，秒。

| 观测 | 样本 | P50 | P90 | P95 |
|---|---:|---:|---:|---:|
| 首个 running | 404 | 0.04 | 0.08 | 0.09 |
| 首段 | 401 | 5.46 | 16.73 | 24.47 |
| 成功终态 | 401 | 5.64 | 17.32 | 26.37 |
| 意图步骤 | 555 | 2.31 | 5.18 | 12.71 |
| 知识检索步骤 | 14 | 42.67 | 45.48 | 77.41 |

样本混合版本、任务和测试流量。步骤可能嵌套且每轮数量不同，不能相加或用分位数差推断单轮生成时间。检索样本少，尚不能代表家庭节能整体。src/rag/rag_engine.py 的 retrieve 调用召回、可选精排、过滤，src/rag/retriever.py 的 HybridRetriever 先语义再 BM25。现有运行记录不足以拆分冷启动、各路召回和精排的贡献。保留模型、权重、预算、阈值和排序不变，下一步做同输入冷暖对照，分段计时，遵循[检索决策约定](../design/retrieval-evaluation-jev-learning-plan-2026-10-15.md)。

### 已实现及校验方法

- P0 运行快照按所有者在一条 SQL 内读取正文和游标。SSE 与 JSON 消费遇缺号保留最后连续位置，重连补发，裁剪后若同 ID 快照已成功则采用最终结果。终态丢弃晚到事件。修复获取传输能力期间停止后输入锁未释放。原有 codex-stream.js 已接入增量渲染、计时和滚动，保留实现。
- P1 Trace.children_of 显式限定出行资料收集及规划范围，控制事件不计入子步骤。状态事件新增 version、step_id、parent_id、finished_at、timing_kind。前端按 ID 更新与嵌套展示，展开能看到时间、公开摘要、检索使用情况和可得数量。历史缺关系则平铺。无跨版本可比较产物的记录不显示比较。
- P2 输入区“先计划”弹窗提供三个可改模板，暂存/恢复限当前弹窗，关闭即清除。确认后将最终步骤与目标交给普通消息流程，保留会话和画像策略，浏览器定位默认不附带，核对身份、会话与定位变化。导航跳转前确认向高德共享起终点和方式。未增加独立后台计划执行器、持久草稿或画像禁用功能，不能推断每个草稿步骤都已执行。未改变既有普通发送和画像写入授权逻辑。
- 新测试先复现缺号跳过、无父子作用域、无一致快照及无计划入口。补充 tests/test_steps1220.py、tests/steps_cursor1220.cjs、tests/steps_ui1220.cjs，扩展 tests/test_stop_browser_1220.py 使假 Agent 输出两个逆序结束的子步骤，经真实 HTTP 到 Chromium 检查 1/2 成功、1 失败后再停止。新资源用 tests/test_chat_experience_asset.py 和 tests/test_startup_assets_20261219.py 核对路径、MIME、加载顺序、数量、压缩及重验证。
- 首次候选测试收集缺 tests/eval/agent_stage_cases_v1.json，补入副本后 104 通过，首页旧断言期望 16 个脚本实际 17；校准为 17 脚本、8 样式及 19 个 script 闭合标签，新增两项资源测试，本地资源测试 13 通过。编译保留 tracker.py 原有 finally 返回警告。

### 发布与验收结论

用户明确本轮零付费呼叫，先发布及访客验证。python scripts/publish_steps1220.py build 生成 20261220-085318-1ccc62，manifest SHA256 d2a8cb7b31bbabfb8a5005a8b29fa4d1c2e5377d9f59d882264d202821218cd0。共 667 文件，9 个限定目标与 658 个未变化文件。其余工作树修改保留。
- python -X utf8 .dev-run/steps1220/check.py 使用候选独立副本、空 .env、独立 DATA_DIR、LLM_MOCK=true、JEV_ROUTING_MODE=off。按[清单](../research/steps1220/checks.json)执行 python -m pytest 加 tests 参数 -q --tb=short --timeout=45，107 通过；node 加 scripts 中的各脚本，12 套通过。Chromium 合成任务验证 360/390/1280/1440 宽度、键盘打开与退出、空步骤拦截、暂存恢复、确认仅发送一次、定位默认不随草稿发送、历史版本变更拒绝、导航拒绝、早停释放和树结构。人工核对 360/390 截图。HTTP 联动场景依旧隔离账号、临时库、假 Agent，未跑全仓。
- python scripts/publish_steps1220.py preflight 通过。首次 apply 在切换前返回 wrong runtime，未切换；复查原 release 仍 running、local_ready=true，隧道重启计数 1，三个身份均匹配。没有足够证据断定短时异常原因。保留原门禁重试 apply，24 个数据库备份并 quick_check 通过，受管切换成功。回退 python scripts/publish_steps1220.py rollback，目标 20261220-083453-0ee0b1。
- python scripts/publish_steps1220.py verify [本机和公网 14 项](../research/steps1220/verification.json) 全过，首页和三个资源字节与候选一致、ready 200、匿名查询 401，新运行服务与隧道重启计数均 0。python -X utf8 .dev-run/steps1220/guest.py [4 组访客检查](../research/steps1220/guest.json) 全过，两入口 390/1280 检查输入、停止提示函数、列表、客户端、打开计划、Esc 取消、无页面横溢。未登录提交真实对话。
- 后续边界：真实模型长阻塞停止、跨运行持久计划修订和可比产物版本、完整画像可选隔离均未验证或实现。本轮限于草稿确认、明确出行父子关系与已有权限边界；若扩展到后台动作，应先为具体动作和数据来源定义并测试授权范围。真实付费调用需要单独有效预算。
## 第 15 节续接（2026-12-20）

### 现网与工作树

从[设计第 15 节](../design/green-agent-codex-experience-20261220.md)继续。git status --short 初查 716 行。现网 20261220-085318-1ccc62 的 rag_engine.py 在首次符合条件的召回后可同步加载重排模型。git diff --no-index 发现工作树另外有 52 行新增、11 行删除，包含冷态跳过重排等变化。该文件完整保留，未作为本次产品候选或测量基线。复核首页、计划脚本、样式均与基线一致后另存 .dev-run/revisions1220/before。不重置、不暂存其他工作。

### 离线检索实验

问题是已观测到的长检索能否仅凭重排冷启动解释。命令 python -B -X utf8 docs/research/revisions1220/probe.py。[可复核脚本](../research/revisions1220/probe.py) 固定旧 release manifest SHA，离线模式，仅使用本地缓存 MiniLM 与 BGE，禁用 GPU。语料 24 条合成短文本，6 个主题重复，预先在单独进程生成向量，内存余弦检索替代生产向量库。使用发布版 RAGEngine.retrieve、HybridRetriever、BM25、FlagReranker 与默认配置，20 候选取 5。相同节电问题，在两个新进程中各取首轮和三次重复测量。无外部模型、真实提问、生产向量读写或重建。

| 毫秒 | [进程一首轮](../research/revisions1220/cold1.json) | [进程二首轮](../research/revisions1220/cold2.json) | 6 次热查询中位数 |
|---|---:|---:|---:|
| 总检索 | 17714.51 | 18143.48 | 3089.45 |
| 编码（含首次加载） | 12123.19 | 15326.98 | 169.08 |
| 其中嵌入加载 | 12034.84 | 15259.63 | 0 |
| 内存向量查询 | 2.59 | 0.38 | 0.59 |
| BM25 | 2.50 | 1.52 | 0.55 |
| 其他召回及融合 | 16.36 | 5.60 | 0.55 |
| 重排（含首次加载） | 5569.74 | 2808.88 | 2885.97 |
| 其中重排加载 | 1797.01 | 1017.48 | 0 |

加载包含 Python 依赖导入及本地模型初始化，进程冷不代表磁盘冷。各列子项不可重复相加。8 次均实际应用重排，最终 ID 顺序一致。首轮主要耗在嵌入加载，热查询主要耗在重排。这个对照不支持仅归因于重排冷加载，也无法还原历史正耗时 14 个步骤中位 42.67 秒的具体原因。没有证据认定线上已提速。后续建议在相同规模和文档长度的脱敏隔离索引上对照预热前后首段及就绪时间、内存和答案质量；未经选型确认不改变检索策略。

### 计划版本与上下文

“先计划”保留本页暂存。展开“保存与比较计划”后，显式保存类型、目标与步骤到当前用户手动笔记，按现有用户内容哈希去重，复用笔记删除流程。需要时分页读取，按格式识别计划，显示当前与保存版的目标和步骤差异。恢复前暂存当前版本，不自动发送，定位与新会话选项均重置。新对话复用现有清理与 start_new 语义，账号画像、记忆和地区推断策略不变。正文若包含手写的地址仍会保存，界面事先说明。未自动同步全部草稿，未把笔记版本等同于任务实际执行记录。

验证前浏览器用例因缺少 plan-library 入口失败，接入后 node tests/steps_ui1220.cjs 覆盖 360/390/1280/1440、键盘、关闭、恶意字符作为文本、保存字段、比较恢复、新会话请求、失败和身份切换后拒绝迟到响应。人工核对 360 截图。python -m pytest tests/test_plan_notes_browser1220.py tests/test_notes_feedback_workflow.py -q --tb=short --timeout=40 共 17 通过。新测试为三个独立 Chromium 页面会话、真实回环 HTTP 笔记接口和临时 SQLite，鉴权用两个合成身份，同账户重复保存一次、重新登录可读、异账户不可见、恢复未发送聊天。未使用真实个人账号。

### 版本与复核

- python scripts/publish_revisions1220.py build，候选 20261220-102237-0fb741，manifest SHA256 7bb08d868c4db98b4313ec8362d097f937063441af0648043f6c413b193bc40f。冻结 667 文件，仅首页、turn-guide.js 和 turn-guide.css 三项来自核对后的工作树，其余 664 项沿用旧版。未改库结构。保留 tracker.py 中 finally 返回的旧警告。
- python -X utf8 .dev-run/revisions1220/check.py 验证独立候选镜像、空 .env、独立 DATA_DIR、LLM_MOCK=true 和 JEV_ROUTING_MODE=off。[清单](../research/revisions1220/checks.json) tests 列表以 python -m pytest 加 -q --tb=short --timeout=45 运行，124 通过。node 执行 scripts 各项首次 13 套通过，旧 chat_feedback_notes_ui 颜色断言在旧版和候选均失败；按设计补记核对主题色、收起宠物需先展开、区间回退和共享报告精度。python -X utf8 .dev-run/revisions1220/recheck.py 核对候选文件后复跑该脚本通过，合计 14 套通过。未跑全仓。
- python scripts/publish_revisions1220.py preflight、apply 成功。备份校验 24 库后受管切换。回退命令 python scripts/publish_revisions1220.py rollback，原版本 20261220-085318-1ccc62。未更改域名、端口或生产数据目录。
- python scripts/publish_revisions1220.py verify [首次结果](../research/revisions1220/verification-first.json) 本机与公网 16 项均通过，但同次受管 local_ready 为 false。两次 public_server.status() 均为运行中、就绪；[独立完整复测](../research/revisions1220/verification.json) 16 项通过、local_ready=true，服务和隧道重启均 0。尚无证据判断单次异常原因。python -X utf8 .dev-run/revisions1220/guest.py [访客](../research/revisions1220/guest.json) 验证本机与公网各 390/1280 宽度打开计划、读取提示登录、关闭及页面宽度。生产未登录、未写入笔记或提交对话，零付费调用。
- 尚未覆盖后台计划自动执行、真实模型长阻塞取消、完整画像隔离和实际业务产物的版本对比。本次比较仅针对用户明确保存的计划版本。后续优先核对真实规模隔离检索及就绪延迟，不把离线合成耗时解释为产品或减排收益。

## 第 16 节 优化批上线(2026-12-21)

在基线 20261220-102237-0fb741 上受管发布优化批:命令回执 outbox(commands.py/short_term.py)、检索冷态跳过精排 + reranker 预热(rag_engine.py/agent_warmup.py)、出行焦点/入口纠错/指标修复(web/index.html/travel-map.js/theory-showcase.js)。新增 tests/test_agent_warmup_opt1220.py。

隔离候选(独立副本、空 .env、独立 DATA_DIR、LLM_MOCK=true、JEV_ROUTING_MODE=off):pytest 17 文件 + 14 套 Node 全部通过;checks.json passed=true 且 manifest_sha256 与候选一致。候选 20261220-153226-23e72b,24 库备份,本机与公网 16 项检查通过(首次公网 ready 瞬时失败,约 20 秒后复测全过;LOCAL 与静态字节一致,restarts 0,local_ready=true)。回退:python scripts/publish_opt1220.py rollback。

边界:公网未用真实模型实测;冷态跳过精排已由预热覆盖(预热完成前首轮走 RRF),但未在真实规模索引上复测首段延迟。

## 第 17 节 动态上下文预算与压缩自检(2026-12-21)

对照小林笔记第 17/29 篇(上下文工程、压缩阈值):新增 `src/agent/context_budget.py`,按 `CONTEXT_MODEL_WINDOW_TOKENS`(默认 32768)扣输出预留(4096)/安全余量(2048)/下一步增长,给出 input_budget、trigger(软触发线)、target(压缩目标线,trigger×0.75)。静态上限 `MODERN_HISTORY_BUDGET_TOKENS=4800`、`CONTEXT_PACK_MAX_CHARS=16000` 保留为硬上限,默认窗口下输出与改动前完全一致,不改变回答效果;窗口更小时自动下调避免溢出。

`context_pack.ContextPack.summary()` 增加 `truncated_sections`、`integrity`(critical=`task` 被截断/拒绝即 ok=false)与 `budget`;`core._context_pack_for_turn`/`_compact_history`/记忆步骤 trace 改用动态预算并记录 `context_budget`。新增 tests/test_context_budget_opt1220.py(8 项),相关 126 项通过。

候选 20261220-161256-d3dd61(668 文件,3 目标),隔离 18 pytest 文件 + 14 套 Node 全过,24 库备份,受管切换,本机与公网验收 all_ok,restarts 0,local_ready=true。回退 `python scripts/publish_ctxbudget1221.py rollback`。

第 3 项核查结论:主链路已收敛为 codex_memory(内部包 CognitiveMemoryHub)+ structured;consolidation 已写入 StructuredMemory 而非旧 long_term;仅 memory_agent.cascaded_recall 未接主路径,留待显式下线或标注。

## 第 18 节 召回排序与会话任务字段(2026-12-21)

- #4 召回排序:新增 `src/agent/recall_ranking.py`,按 相关性(原始 score)× 来源可信度 × 新鲜度(180 天半衰期,缺失时间中性 0.8,下限 0.4)排序;tier0 摘要始终置顶;历史类提问(history_query)把最佳归档命中原样提升到 tier0 之后,保证不被 top-k 挤出。importance 展示口径不变。
- #6 会话任务字段:`session_state.state_from_turn` 增补 `task.core_intent`(goal 归一化截 60 字,仅限归属匹配的 active 任务)、`task.completed_steps`(trace 中 done 计数 ≤100)、`task.current_subtask`(取自 step);超过 1100 字节时先丢弃这些可选字段再落库。
- #3/#5/#7 核查:主链路已收敛为 codex_memory(内含 CognitiveMemoryHub)+ structured;ExperienceStore 已具备 candidate/verified/active/superseded/revoked 与 holdout/regression 独立性校验、rule_digest 版本核对;#7 已具备约束/更正优先与助手承诺保留,保持确定性抽取不做 LLM 摘要。
- 新增 tests/test_recall_ranking_opt1221.py(5)、tests/test_session_state_opt1221.py(3);相关 55 项通过。候选 20261220-161944-6ca914(669 文件,3 目标),隔离 22 pytest 文件 + 14 套 Node 全过,24 库备份,本机与公网验收 all_ok,restarts 0,local_ready=true。回退 `python scripts/publish_recall1221.py rollback`。

## 第 19 节 公司化多 Agent 层上线(2026-12-21)

多 Agent 公司模式实现并受管上线(默认 `AGENT_COMPANY=off`,行为与旧路径一致;打开后出行/节能设成票化编排)。代码:`src/agent/company/{org,events,tickets,scope,policy,orchestrator,delegate}.py` + `adapters/{travel,energy}.py`;`src/server/stream_runs.py` 新增 `item/plan/approval/artifact` 事件与 emitter 注入;`src/agent/core.py` 两处领域派发经 `_company_worker` 包装;`src/server/routers/system.py` 注册静态资源;`web/stream-client.js` 分派新事件;新增 `web/company-panel.{js,css}`(独立面板,未接入 index.html)。

- 契约:票(Ticket)状态机 open→running→done|blocked|failed|cancelled,版本递增、事件只由真实状态驱动;`scoped_context` 按角色白名单裁剪(evidence_refs 永不丢,超预算先截字符串/丢可选键);policy 审批动作、单写者、token 上限;orchestrator 规则分流(节能词优先、其次出行词、其余 general 直达不开票)。
- 出行部:6 角色票(intake→verify_places→routes→carbon_cost→reviewer→presenter),每角色只见 scope 裁剪上下文,reviewer/澄清可阻断,审批(定位/导航/写偏好)与产物事件,证据引用去重上限 32。
- 节能部:6 角色票(intake→estimate→candidates→reviewer→weekly→presenter),审批(写画像/委托级别/开始追踪)与报告 artifact,委托/约束/来源由上游 service 与 reviewer 把关。
- 委托模式(delegate):`AGENT_COMPANY=on` 时把现有出行/节能 handler 作为部门 worker 包进票层,响应对象原样返回;票/产物仅从 handler 返回的 trace/tool_result 已观测阶段派生,handler 异常原样抛出;公司层记账异常不丢已成功的响应。
- 测试:公司内核 26、委托 4、流事件落盘 1、出行 5、节能 7;相关回归 test_stream_runs/trace_profile_jev/context_budget/recall_ranking/session_state 108 passed;Node company_panel_ui/stream_terminal_snapshot/stream_framing 通过。
- 候选 20261220-163408-ee2ac8(682 文件,17 目标,新增 12 文件),隔离 pytest + 16 套 Node 全过,24 库备份,受管切换,本机与公网验收 all_ok,restarts 0,local_ready=true。回退 `python scripts/publish_company1221.py rollback`。
- 边界:公司面板尚未挂进 index.html;adapters 的真实 service 接线(把现有 handler/guard 作为每角色 service)与 S5 token 计量待下一片;`AGENT_COMPANY=on` 仅完成委托包装路径的单元/流测试,未在真实模型下验证。

## 第 20 节 守卫服务接线与公司面板挂载 + 隔离开关验证(2026-12-21)

- 出行服务 `src/agent/company/services/travel_services.py`:reviewer 委托 `travel/plan_check.check_plan`(status/problems parity)、carbon_cost 委托 `comparable_carbon.choose_carbon/route_label`、presenter 仅透传含 ref 的 artifacts;异常统一脱敏为 PLAN_CHECK_ERROR/CARBON_COMPARE_ERROR;build_services 支持 overrides;intake/verify_places/routes 需完整领域栈未接线。
- 节能服务 `src/agent/company/services/energy_services.py`:reviewer 委托 `energy/constraint_application.evaluate_candidates`(合法 id 预校验,NO_CANDIDATES/INVALID_CANDIDATES/ALL_EXCLUDED/REVIEW_ERROR,delegation_level→needs_confirmation)、estimate 走 `estimation.household_electricity_scenario`(NEED_HOUSEHOLD/ESTIMATE_ERROR)、presenter 透传不伪造;candidates/weekly 未接线。
- 前端挂载:`web/index.html` 引入 company-panel.js/css,新增 `#company-panel` 容器;主聊天 createRun 增加 onItem/onPlan/onApproval/onArtifact 惰性挂载(首个事件才显示),新会话/切会话/重置身份时 `_resetCompanyPanel()`;审批按钮仅派发 `company-approval` 事件,不宣称服务端已批准;`tests/test_startup_assets_20261219.py` 计数更新为 18 脚本/9 样式/20 闭合标签。
- 测试:出行服务 16、节能服务 24;联合回归(公司内核/委托/流事件/两部门/服务/stream_runs/资源计数)124 passed;Node company_panel_ui / company_panel_mount_ui / stream_terminal_snapshot PASS。
- 隔离候选(verify 副本)开 `AGENT_COMPANY=on` 跑 `tests/test_steps1220.py` + `tests/test_travel_energy_staged_lifecycle_20261218.py`:9 passed(委托包装不破坏真实 handler 路径)。隔离候选内合成计量:出行 6 角色 scoped ctx 合计约 154 tokens、节能约 162 tokens(空上游输入,仅证明白名单裁剪生效,不能外推真实流量)。
- 候选 20261220-164257-7e08d5(685 文件,4 目标),隔离 pytest + 17 套 Node 全过,24 库备份,受管切换,本机与公网验收 all_ok,restarts 0,local_ready=true。回退 `python scripts/publish_services1221.py rollback`。
- 生产 `AGENT_COMPANY` 仍为 off;开启需在 PROD_ENV 加 `AGENT_COMPANY=on` 并重启应用(未执行,待确认)。

## 第 21 节 生产开启 AGENT_COMPANY(2026-12-21)

按用户确认,在 `.env.prod` 追加 `AGENT_COMPANY=on`(改动前备份 `.dev-run/envprod1221/.env.prod.bak`,sha256 前缀 3950298bf3d1044e,1194 字节;未输出密钥内容),执行 `python scripts/public_server.py restart-app` 重启应用子进程。结果:release 仍为 20261220-164257-7e08d5,status running,local_ready=true,restarts.server=1/tunnel=0,server pid 37176;本机 /api/ready 200、公网首页 200;`child_environment()` 只读验证 AGENT_COMPANY=on。未调用真实模型、未提交对话。

回退:恢复 `.dev-run/envprod1221/.env.prod.bak` 覆盖 `.env.prod` 后执行 `python scripts/public_server.py restart-app`;或去掉 AGENT_COMPANY 行重启。开启后出行/节能经 `delegate` 包装:响应不变,额外产生 item/plan/artifact 事件并可在首页 company-panel 显示;真实模型下的效果与 token 对照仍待观测。

## 第 22 节 公司面板问题修复(2026-12-21)

线上开启 AGENT_COMPANY 后,面板出现「完成 0 个阶段/计划全部待开始/产物为 run:... 原始引用/无关闭入口」。已先恢复 `.env.prod` 备份并 restart-app 关闭该开关(AGENT_COMPANY 不在子进程环境,运行正常),随后修复并发布:

- `delegate.py`:阶段改从真实 `trace` 对象(handler kwargs['trace'].steps,兼容 response.trace)读取,按实际步骤标签最长匹配映射到角色;不再发固定计划轨(`suppress_plan=True`)与伪造产物;lead 摘要改中文部门名(出行部/节能部)且 0 阶段时写「已完成本轮处理」。
- `orchestrator.py`:支持 adapter.suppress_plan,跳过初始/最终 plan 事件。
- `web/company-panel.js/css`:新增关闭按钮(×,onClose)、部门/角色/产物类型中文标签、空区段(计划/票/审批/产物)默认隐藏、reset 清理、close() 方法。
- `web/index.html`:_companyView 传 onClose(关闭后清空并隐藏宿主、下次事件重建);_resetCompanyPanel 置空控制器并清空宿主。
- 测试更新:delegate 单测(无 plan/artifact、按 trace 事件生成阶段票)、stream e2e(仅 item 事件)、company_panel_ui 新增 cleanup/中文标签/关闭测试;全部通过(45 项相关 pytest + 3 套 Node)。
- 候选 20261221-004955-33cf49(685 文件,5 目标),隔离 pytest + 17 套 Node 全过,24 库备份,受管切换,本机与公网验收 all_ok,restarts 0。回退 `python scripts/publish_fix1221.py rollback`。
- 生产 AGENT_COMPANY 仍为 off;修复已上线但未启用,启用时机待用户决定。
