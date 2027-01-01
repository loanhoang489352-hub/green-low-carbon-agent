# REA 逆向 Codex 效果 → 公司化多 Agent 优化两大主打功能(出行 / 节能)

2026-12-21。方法沿用 [REA 证据法](codex-rea-agent-experience-2026-12-06.md):行为 → 公开证据 → 源码落点 → 未知。只采用 Codex 公开协议(app-server / protocol_v1)与可见界面效果;不把社区重建或私有桌面实现当事实。本文是设计稿,先设计后开发,每片独立隔离验证、受管发布。

## 0. 范围

主打两大功能:**低碳出行规划**(`src/agent/travel/`, `skills/low-carbon-travel`, `web/travel-map.js`)与**家庭节能规划**(`src/agent/energy/`, `skills/energy-planning`, `web/energy-card.js`)。目标:用 Codex 的「可见执行 + 计划 + 子任务 + 审批 + 产物」效果逆向出前后端细节,把两个功能组织成一家**多 Agent 公司**(职责、交接、审查、预算),同时用机制把每任务 token 压到最低且不降任务完成质量。

## 1. REA 逆向对照(行为 → 证据 → 现状 → 设计动作 → 未知)

| Codex 可见效果 | 公开证据 | 本项目现状 | 设计动作 | 未知 |
|---|---|---|---|---|
| Turn/item 生命周期独立事件,增量与工具项分离 | app-server 协议 Turn start/completed、item started/completed、delta | `stream_runs.py` Run+seq、`trace.py` step_id/parent_id、`stream-client.js` 去重 | 保留 Run 为唯一事实源,新增 `item` 事件承载"部门/角色/票" | 桌面端私有 RPC 未知 |
| 计划(plan)可见、状态来自真实执行 | 协议 plan 更新项 | `turn-guide.js` 计划草稿仅发送前 | 新增 `plan` 事件 `{version,steps[{id,title,status,owner,depends_on}]}`,状态只由 item 事件驱动 | 服务端自动重规划未知 |
| 子智能体并排可见:名称/状态/时间/摘要/来源 | 任务摘要可见子代理数与耗时 | `trace` 只有步骤,无"票"与部门 | 票(Ticket)树 + 角色作用域 + 耗时/证据引用 | 子代理调度算法未知 |
| 审批:动作前确认,权限在模型外执行 | 协议 approval 项 + 沙箱 | 已有定位/导航/画像确认(`plan-location-note`、导航确认) | `approval` 事件(请求/决定/过期),由 `company_policy` 强制 | 沙箱实现细节未知 |
| 产物/变更可见(文件 diff、并排) | 记忆平台显示文件增删与并排变更 | 路线卡片/地图、节能报告 HTML、`reports` 路由 | `artifact` 事件 `{id,type,version,ref,hash}`,出行/节能各注册渲染器 | 客户端元件实现未知 |
| 上下文/模型/强度可见 | 新聊天展示上下文、模型、思考强度 | `context_pack` 分区与 `context_budget` 动态预算 | 每票最小作用域资料包,注入预算与丢弃原因进 trace | 真实内部注入策略未知 |
| 线程/轮次可恢复、取消可传播 | turn 状态持久化、cancel | Run 快照、seq 续传、协作式取消 | 票状态随 Run 事件落盘,重连按 seq 续;审批过期重估 | 强杀外部调用未知 |
| 记忆平台(可纠正/删除的可持久页) | 用户反馈纠错 | `codex_memory` 三分区 + pin/correct/forget | 公司内只由"记忆与画像部"单写,其余角色只读引用 | — |

不宣称:绿色智能体拥有 Codex 的代码编辑、shell 沙箱、通用任务规划或同等成功率。REA 的"证据→未知"逐项保留未知列。

## 2. 公司化多 Agent 架构

新增 `src/agent/company/`(默认开关 `AGENT_COMPANY=off`,灰度打开;旧单 Agent 路径保留为回退):

```
src/agent/company/
  org.py          # Role/Department/Ticket/Artifact 数据契约(Mapping/JSON 化,zod/ts 同构到前端)
  orchestrator.py # CEO/受理台:意图分流、决定"直达"还是"开票"、唯一终答写者
  tickets.py      # TaskTicket 状态机:open→running→(blocked|done|failed|cancelled),版本号、owner 校验
  bus.py          # 复用 stream_runs 事件日志 + trace:发 item/progress/handoff/approval/artifact/result
  context_scope.py# 每票最小 ContextPack(只给本票 inputs+evidence_ref,不给全历史/别部门数据)
  policy.py       # 单写者、证据绑定、副作用前审批、预算/超时、升级用户
  guard.py        # 领域确定性校验适配(travel plan_check、energy constraint_application/review)
  adapters/       # travel.py / energy.py:包装现有 handler/route_handler/planner,保持原核验与输出契约
```

### 2.1 组织图("完整公司")

- **CEO / 受理台**(`orchestrator`):理解请求 → 分流到出行部/节能部;简单问题走确定性直达(不摆公司架子);持有 Run 级预算与最终答案唯一写权。
- **出行部**(Lead + 专项):
  - 资料收集/澄清(intake):槽位(出发地、目的地、时间、方式、硬约束、定位授权)
  - 地点核验(verify_places):geocode/POI/消歧,未核验地如实标出
  - 路线与天气(routes):公交/骑行/步行/驾车 + 天气,只给起终点/时间/方式
  - 碳排与费用(carbon_cost):只拿路线段,按可核验边界给数
  - 方案审校(reviewer):`plan_check` 覆盖/部分/约束/可行性;可一票否决
  - 呈现(presenter):候选对比、地图 artifact、推荐与待确认项
- **节能部**(Lead + 专项):
  - 家庭采集(intake):周期、家电、约束、委托级别(0–3)
  - 估算(estimate):用量/排放因子/假设显式化
  - 行动候选(candidates):零成本/几十元/需预算分组(planner/variants/jev_ranker)
  - 审校(reviewer):`constraint_application`+`review`+source_ref 防幻觉;可一票否决
  - 周计划与追踪(weekly/tracker):今日行动卡、一周安排
  - 呈现(presenter):方案卡 + HTML 报告 artifact
- **后台共享部门**(只读服务 + 单一写口):
  - 知识/证据中心:`rag_engine`/ontology/wiki,以 `evidence_ref` 传递
  - 记忆与画像部(`codex_memory`/`structured`/profile):唯一写入方
  - 合规与审计(`guard`/`audit`/PII):副作用前审批、脱敏
  - 质检部(QA):终答前证据核对、约束核对、指标记录(确定性,不额外调 LLM)
  - 报告部:artifact 生成/版本/路由(`reports`)

### 2.2 票(TaskTicket)契约(后端与前端同构)

```json
{"ticket_id":"t1","run_id":"r1","parent_id":"t0","department":"travel|energy|shared",
 "role":"intake|verify_places|routes|carbon_cost|reviewer|presenter|...",
 "goal":"...","constraints_version":3,"inputs":{"slots":{},"evidence_refs":[]},
 "budget":{"tokens":1200,"deadline_ms":8000},
 "status":"open|running|blocked|done|failed|cancelled",
 "summary":"<=200字","evidence_refs":[],"artifact_refs":[],"error":null,"version":1}
```

规则:子票只拿本票 `inputs` 与 `evidence_refs`;跨票传引用不传正文;单写者(同一 artifact/答案只有一个 owner);`reviewer` 不通过则票 `blocked` 并带原因码;任何写画像/导航/外发前必须产生 `approval`;所有票状态变化落 Run 事件日志(可重连恢复)。

### 2.3 后端接口与落点

- `server/stream_runs.py`:新增事件 `EVENT_ITEM`(`payload={ticket_id,parent_id,department,role,status,version,started_at,finished_at,elapsed_ms,summary,evidence_refs,artifact_refs,error}`)、`EVENT_PLAN`(`{version,steps[]}`)、`EVENT_APPROVAL`(`{approval_id,action,target,data_scope,status,expires_at}`)、`EVENT_ARTIFACT`(`{artifact_id,type,version,ref,sha256}`)。只用真实时间/状态,由服务端下发。
- `routers/runs.py`:快照含 `plan/tickets/approvals/artifacts` 的聚合只读视图;审批决定走新端点(鉴权+owner+会话+版本校验,过期重估)。
- `agent/core.py`:`chat_enhanced` 在 `AGENT_COMPANY=on` 时委托 `company.orchestrator.handle(...)`,否则原路径;`adapters/travel.py`、`adapters/energy.py` 直接复用 `travel/route_handler.py`/`handler.py` 与 `energy/handler.py`/`planner.py`/`review.py` 的核验与输出,不重写业务规则。
- 现有 guards 复用为 `company/guard.py`:出行 `plan_check`、`comparable_carbon`;节能 `constraint_application`、`source_ref` 校验、`delegation` 级别。

### 2.4 前端接口与落点

- `web/stream-client.js`:新增事件分派 `onItem/onPlan/onApproval/onArtifact`,沿用 seq 去重与断线续传;终态仍由 Run 快照校准。
- 新增 `web/company-panel.js`(+`company-panel.css`):组织/票树(部门→角色,状态、起止、耗时、≤200 字摘要、证据/产物引用)、计划轨(状态只从事件来)、审批卡(展示目的/目标/共享数据,身份/会话变化即失效)、产物区(按 `artifact.type` 委托给 `travel-map.js` 或 `energy-card.js`)。
- 交互:详情默认折叠、可展开;360/390/1280/1440 无横向溢出;失败/取消/等待用户单列;不伪造百分比/思考内容。

## 3. 两大功能的功能设计(公司内流转)

### 3.1 低碳出行(主流程)

`CEO 分流 → travel Lead 开票` →
1. `intake`:解析槽位;规则/槽位先填,只有不确定才调模型;缺项 → 澄清票(blocked + 待答项)。
2. `verify_places`:地点核验/消歧,未核验地标记,不伪造路线。
3. 并行 `routes` × `weather`(独立步骤才并行)。
4. `carbon_cost`:仅基于路线段与已核验因子,保留可核验边界。
5. `reviewer`:`plan_check` 检查覆盖/部分/约束/可行性;不通过则退回或向用户确认。
6. `approval`:使用浏览器定位、跳转高德分享起终点与方式、写出行偏好。
7. `presenter`:方案对比 + 地图 artifact + 推荐;用户确认后锁定路线。

细节:选站/选酒店沿用逐站确认与已验证未选点复用(同任务/版本/日签名/时效);每个 specialist 的注入只含本票槽位与证据引用;可核验碳排标签与共享数值格式化由 presenter 统一输出。

### 3.2 家庭节能(主流程)

`CEO 分流 → energy Lead 开票` →
1. `intake`:周期、家电、约束、委托级别;结构化画像已有事实直接引用,不重问。
2. `estimate`:用量/排放估算显式标注 estimated/status/period/source。
3. `candidates`:按零成本/低预算分组排序(planner/jev_ranker),带 source_ref。
4. `reviewer`:约束应用 + 委托级别 + 防幻觉(source_ref 必须存在);首项与行为提示锚定同一行动。
5. `approval`:写家庭事实到画像、超出委托级别的动作。
6. `weekly/tracker`:今日行动卡 + 一周安排;确认草稿匹配时保留合法顺序与 ID,跳过重复模型解释。
7. `presenter`:渐进披露(突出一项可执行行动 + 场景 + 精简备选),完整候选/约束/来源可查;生成报告 artifact。

## 4. 极致压缩 token 的机制(不降质量)

1. **确定性直达 / 懒开票**:规则或已填槽位能确定的直接处理,不开子票、不调模型;只有模糊语言才升级 LLM。简单问题不摆公司架子。
2. **角色作用域最小上下文**:每票经 `context_scope` 用 `context_pack` + `context_budget` 生成最小资料包,不继承全历史、不注入别部门数据;按角色设硬上限(如 routes 800 / reviewer 1200 tokens)。
3. **证据传引用不传正文**:票间只传 `evidence_ref`(URL/哈希/ID),需要时用 `offload_store` 句柄按需展开,避免长文/RAG/地图 JSON 重复注入。
4. **结构化紧凑协议**:票消息是短 JSON 字段,摘要 ≤200 字;状态事件只带必要字段,不写散文式过程。
5. **同任务版本内复用**:按 `账号+会话+ticket/artifact/inputs_hash` 缓存已核验结果(扩展已有未选点复用到节能估算/候选集);跨任务不缓存、绝不跳过确认与核验。
6. **并行只给独立步骤 + 失败快退**:依赖步骤串行;硬失败/否决立即结束本部门,不空转其它角色。
7. **确定性 QA 不调模型**:约束、数值、来源、委托级别由 `guard` 检查;只有真正歧义才升级一次审校模型调用。
8. **输出单写者**:各票只产出结构化字段与短摘要,最终回答由 presenter 一次组装;流式只推增量,不重复正文。
9. **预算护栏**:每票 token/deadline 来自 `RunBudget` + `context_budget`,超限先丢可选增强(非硬约束/证据),并在 trace 记录丢弃原因。
10. **模型分级(仅当服务端已支持)**:分类/摘要用便宜模型,规划用强模型;不虚构未支持的模型切换。

## 5. 实施切片(每片隔离测试 → 受管发布,`AGENT_COMPANY=off` 时行为完全不变)

- **S0 契约**:`company/org.py` 票/事件 schema + 校验;`stream_runs` 新事件类型往返(隔离测试)。
- **S1 编排骨架**:`orchestrator` + 直达判定 + `adapters` 包现有 travel/energy 入口;影子模式(只产生票事件,不改回答)对照现网输出一致性。
- **S2 出行公司化**:票化流程 + 角色作用域上下文 + 审批/产物事件;与现 `route_handler` 同输入一致性回归(含未核验地、选站复用、定位缺失)。
- **S3 节能公司化**:票化流程 + 守卫 + 草稿确认幂等;与现 `energy/handler` 一致性回归(含委托级别、空候选、source_ref)。
- **S4 前端**:`company-panel` + 审批卡 + artifact 渲染;360/390/1280/1440 与断线续传回归。
- **S5 计量**:记录每票注入 token(估算)、调用数、复用命中、完成率/澄清轮数/P95;与旧路径对照,质量不降才放量。

## 6. 验收与度量

- 正确性:同一合成/黄金集下路线候选、节能方案、约束与来源与旧路径等价或有据提升;未核验内容不升级为事实。
- 任务完成:完成率、澄清轮数、首答/P95 时延、断线恢复成功率、取消时延。
- Token:`injected_tokens/task`(分部门/角色)、模型调用数、缓存/复用命中、超预算丢弃项;质量指标不降即视为压缩有效。
- 安全:无原始 payload/坐标/密钥进 trace;审批不可绕过;跨账号/跨会话不串数据。

## 7. 风险与未知

- Codex 内部调度、私有协议、桌面端元件实现未知,本设计只借公开事件合同与可见效果。
- 多 Agent 的额外编排本身有开销,所以默认直达、懒开票、作用域裁剪是硬约束,不是可选项。
- 需要真实运行样本验证"公司化"是否提升完成率;未验证前不改旧路径、不宣称 RSI 或同等能力。
