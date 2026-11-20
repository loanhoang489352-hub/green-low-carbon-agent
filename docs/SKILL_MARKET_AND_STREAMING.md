# 技能市场 + 流式输出重构(2026-11)

> 本文档记录两件事的完整设计与落地:
> ① **技能市场(Skill Market)** —— 把低碳出行等能力做成可安装/可分发/可卸载的技能包,智能体拥有自己的"应用商店";
> ② **流式输出重构** —— 去掉伪状态,做到「断了能续 / 续了不重 / 重了不卡」。
>
> 参考来源:REA(`github.com/morluto/rea`)的 MCP catalog + doctor 设计,以及 GitHub 上"逆向 Claude Code 架构"系列工程经验
> (Dive into Claude Code 论文的 harness 视角、OpenHarness / learn-coding-agent 等)。

---

## 一、从逆向工程里能抄什么(以及不能抄什么)

逆向工程的产物不是"源码",而是**契约与失败模式**。本项目从中提炼出 5 条可直接落地的经验:

| 逆向对象 | 观察到的机制 | 本项目的落地 |
|---|---|---|
| REA 的 `mcp-catalog.json` | 能力用**机器可读的清单**描述,而不是靠目录约定猜 | `src/skill_market/manifest.py`:`SkillManifest` 统一契约(`skill.json` / `SKILL.md` front-matter 双来源) |
| REA 的 `rea doctor` | 安装之后要能回答"这套东西到底能不能跑" | `src/skill_market/doctor.py`:清单/入口/依赖工具/校验和/权限 5 项体检 |
| REA 的错误语义 | "客户端超时 ≠ 服务端已停";未解析 ≠ 不存在 | 流式接口把**客户端 deadline** 与**服务端运行预算**分开;重连只补事件,不重跑 |
| Claude Code harness(98% 是 harness) | 模型只占 1.6%,其余是权限/工具/上下文/记忆 | 技能以 **低上下文成本**的方式扩展能力(符合 Anthropic 的 hooks/skills/MCP 分层) |
| Claude Code 的 AsyncGenerator 状态机 | 流式是状态机,不是 while 循环 | `src/server/stream_runs.py` 运行状态机:`queued→running→done/failed/cancelled/interrupted` |

**不该抄的**:REA 允许"运行目标"(执行被分析的二进制),那类能力必须隔离进程;本项目的技能包是纯 Python,
但仍然按"下载来的代码"对待 —— 静态扫描 + 权限声明 + 同名不覆盖宿主。

---

## 二、技能市场

### 2.1 分层

```
src/skill_market/
├── manifest.py   清单契约(SkillManifest):name/version/entry/requires_tools/permissions/sha256
├── safety.py     静态安全扫描(AST):危险调用 → 所需权限;未声明即拦截
├── catalog.py    四源目录:builtin / local / installed / remote,带搜索打分
├── installer.py  安装/卸载/更新:local: / gh: / url: / catalog: 四类来源
├── loader.py     热加载:装完即生效,禁用/卸载可干净回滚
├── doctor.py     自检:5 项体检
└── store.py      持久化(SQLite data/skill_market.db)
```

### 2.2 技能包长什么样

第一方包:`skills/low-carbon-travel/`

```
skills/low-carbon-travel/
├── skill.json   清单(name/version/description/entry/requires_tools/permissions/tags)
├── SKILL.md     Anthropic Skills 规范文档(人读 + 给别的宿主用)
└── skill.py     入口:def register(api)
```

`register(api)` 与 `plugins/` 同一契约:`api.register_tool / register_skill / add_route / get_tool / get_agent`。

**可移植性**:`skill.py` 优先复用宿主内置的 `LowCarbonTravelSkill`;宿主没有就退化成"可移植版",
只依赖宿主的 `travel_planning` 工具 —— 这样同一个包能装到别的智能体宿主里。

### 2.3 安全模型

市场包 = 下载来的代码,和 `plugins/`(开发者放的)同一信任域,所以:

1. **静态扫描**(安装前):AST 扫描 `.py`,识别 `eval/exec/compile`、子进程、外网请求、文件删除、
   写文件、`pickle`、`ctypes` 等行为,映射到权限:
   `process:spawn` / `network:outbound` / `fs:write` / `fs:delete` / `eval:dynamic` / `native:ffi`。
2. **权限对账**:清单里 `permissions` 没声明的行为 → **拒绝安装**(可 `force` 覆盖,但会留痕)。
3. **解压防穿越**(zip-slip):归档内绝对路径 / `..` 越界路径 / 符号链接 → 直接拒绝。
4. **同名不覆盖宿主**:宿主已有的技能/工具优先,市场包被跳过(避免劫持核心能力)。
5. **市场包的路由强制 `auth_required=True`**(不给公开端点)。
6. 装完跑 `doctor`:依赖工具缺失 → 降级提示,不崩溃。

### 2.4 API

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/skills` | GET | 目录列表(`q` 搜索、`scope` 过滤 builtin/local/installed/remote) |
| `/api/skills/installed` | GET | 已安装清单 |
| `/api/skills/install` | POST | 安装(`source` 支持 `local:` / `gh:` / `url:` / `catalog:`) |
| `/api/skills/uninstall` | POST | 卸载(回滚工具/技能/路由) |
| `/api/skills/update` | POST | 按原来源更新 |
| `/api/skills/toggle` | POST | 启用/禁用 |
| `/api/skills/doctor` | GET | 自检报告 |
| `/api/skills/catalog/refresh` | POST | 刷新远程目录缓存 |

前端:聊天页新增「🧩 技能市场」标签页(`web/skills.js`),可搜索、安装、启停、卸载、看自检。

---

## 三、流式输出重构:六个维度

### 3.1 旧链路的四个硬伤

| 硬伤 | 位置 | 后果 |
|---|---|---|
| 断开即中止 | `server/routers/chat.py` `emit()` 写失败 → `cancel_event.set()` | 没有"续"的概念,断线=白跑 |
| 事件只在内存 | `server/chat_jobs.py` `deque(maxlen=1024)` | 进程重启即丢;超出即静默丢 |
| 恢复时重复 | `web/index.html` `pollChatJob` 恢复时 `cursor = 0` | 重放全部保留事件 → 正文重复 |
| 伪状态 | 前端 `showTypingIndicator('正在思考...')` | 与后端真实进度脱节 |
| 长回答发涩 | `target.textContent = streamText` 每个 delta 重写整段 | O(n²) 重排 |

### 3.2 新链路

```
POST /api/runs                (幂等:同一 client_run_id 不重复执行)
   │  → { stream_id, status, cursor }
   ▼
GET /api/runs/<id>/events?after=<seq>
   │  Accept: text/event-stream → SSE(id: seq, 支持 Last-Event-ID)
   │  Accept: application/json   → 轮询快照(同一 after 语义)
   ▼
事件流:status(真实阶段) / delta(正文) / result / error / end
```

数据落盘(SQLite `data/stream_runs.db`):

- `stream_runs`:`stream_id / user_id / client_run_id(唯一键) / status / phase / partial_text / result_json / attempt`
- `stream_events`:`(stream_id, seq)` 主键,`seq` 单调递增 —— 落盘后再推送,**重放永远是权威来源**
- `stream_metrics`:监控计数

### 3.3 六个维度逐条落地

| 维度 | 实现 | 关键代码 |
|---|---|---|
| **① 断线恢复** | 客户端断开**不**中止运行(事件继续落盘);重连带 `?after=<seq>` 或 `Last-Event-ID`,服务端重放缺失事件;进程重启时把遗留 `running` 标成 `interrupted`(半截正文保留,可续写) | `stream_runs.py:mark_orphaned_runs_interrupted` / `runs.py:_events_sse` |
| **② 去重** | 事件 seq 单调;客户端 `seq <= lastSeq` 直接丢弃;服务端同一 `client_run_id` 幂等,重复提交不二次烧 token | `web/stream-client.js:_handle` / `stream_runs.py:start_run` |
| **③ 渲染** | 只 `append` 不重写(`TextNode.appendData`)+ `requestAnimationFrame` 合帧;状态文案由服务端 `status` 事件下发,前端不再自编 | `web/index.html:appendDelta` / `web/stream-client.js` |
| **④ 续写** | `POST /api/runs/<id>/continue`:以 `partial_text` 为前缀续写,服务端对首段做**重叠裁剪**(`trim_overlap`),前端按钮「▶ 继续生成」 | `stream_runs.py:trim_overlap` / `runs.py:runs_post` |
| **⑤ 重试** | 传输层:指数退避 + 抖动自动重连;轮次层:同一 `client_run_id` 幂等(不会双跑);续写层:失败且有半截正文 → 续写而不是重跑 | `web/stream-client.js:_consume` |
| **⑥ 监控** | `/api/stream/stats`:并发数、完成率、失败率、平均耗时、重连数、重放事件数、去重抑制数、续写次数;服务端落 `stream_metrics` | `stream_runs.py:stats` |

### 3.4 状态机

```
queued ──► running ──► done
   │           │
   │           ├──► failed      (provider 异常,error 已脱敏)
   │           ├──► cancelled   (用户点停止)
   │           └──► interrupted (进程重启遗留,可 continue)
```

`phase` 字段存**真实阶段**(读取记忆 / 理解意图 / 检索知识库 / 生成回答 …),
前端状态条直接显示它 —— 这是"去伪状态"的落点。

### 3.5 兼容与灰度

- 新增独立端点 `/api/runs*`,旧 `/api/chat/stream-trace` 与 `/api/chat/jobs` **保持可用**。
- `/api/chat/capabilities` 增加 `runs: true`;前端探测到才走新通道,否则退回旧链路(老部署无感)。
- 页面刷新后:未完成的运行会提示「▶ 接上上一轮未完成的回答」,点一下按 seq 续传。

---

## 四、测试

- `tests/test_skill_market.py`(18 个):清单解析/校验、安全扫描真阳性与不误报、安装-卸载-启停全链路、
  未声明权限拒绝安装、zip-slip 拒绝、doctor 体检、第一方包合法性。
- `tests/test_stream_runs.py`(21 个):事件单调 seq、落盘后重放、按 seq 续传、幂等启动、
  真实阶段事件、失败脱敏、中止、续写重叠裁剪、监控指标、路由幂等。

---

## 五、后续(可继续做)

1. 远程目录源:接 `skills.sh` 生态或自建 index(`SKILL_MARKET_CATALOG_URL`)。
2. 技能市场前端加"评分/安装量"(目录 schema 已留字段)。
3. 续写时把已产出的正文作为 prompt 前缀可能引起重复 —— 当前靠重叠裁剪兜底,
   长期可让模型侧支持"从第 N 字符继续"的原生接口。
4. `stream_events` 目前只保留尾部 4000 条;长会话可改为分段归档。
