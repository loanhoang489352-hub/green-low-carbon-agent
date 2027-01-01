# 最新线上会话上下文、记忆唤醒与多轮衔接针对性优化设计（2026-12-23）

## 1. 目标与范围

针对 2026-12-19 至 2026-12-22 线上最新生产会话（只读脱敏审计，共 14 段会话）暴露出的上下文过早折叠、多轮任务槽位失忆、补充问卷退出死锁、风格切换中断坍缩、长期记忆 Tier-0 恒为空以及已确认行程快照超限省略等问题，在当前线上运行版本 `20261222-013110-1b2f34`（manifest SHA256：`475311448464ed6a523105bf71fabd9e563db0bd0def421564e998ff793b2c38`）及工作区待发布候选 [experience1222.md](file:///d:/green-agent/docs/design/experience1222.md) 基础上，实施可验证、零隐私泄漏、可一键回退的针对性修复并完成受管上线。

明确边界：
- **不触碰论文文稿**（保持“暂停论文同步”约束）。
- **不静默修改需用户审批的模型/阈值/权重**：不更改 Jev 路由模型、置信度阈值与预算配置，不更改三路检索排序模型与融合权重（遵循 [retrieval-evaluation-jev-learning-plan-2026-10-15.md](file:///d:/green-agent/docs/design/retrieval-evaluation-jev-learning-plan-2026-10-15.md)）。
- **生产库严格只读与脱敏**：所有诊断均以只读 URI 读取 `data-prod/`，本文档与测试代码不包含任何真实用户原始私密文本、精确坐标或密钥。
- **保留工作区未提交文件**：采用基于线上基线 `20261222-013110-1b2f34` 的白名单文件叠加构建候选 release，不回滚或覆盖工作区其他历史改动，不打包 `knowledge_base/sources.json` 与 `knowledge_base/增量更新/update_log.json`。

---

## 2. 线上脱敏取证与根因定位（2026-12-23 只读审计）

| 编号 | 脱敏线上证据（会话前缀与轮次特征） | 代码级根因定位 | 用户体感问题 |
| --- | --- | --- | --- |
| **F1** | 会话 `a087199e`（12 轮）：第 8 轮 `estimated_history_tokens = 1464 / 4800`（69.5% 预算闲置）即发生 `folded_message_count = 2`；第 12 轮 `2582 / 4800`（46.2% 预算闲置）却折叠掉前 10 条消息（第 1–5 轮原始目标、出发日、起点、住宿与风格确认轮）。 | `src/agent/context_compactor.py:prepare_history()` 在检查 4800 token 预算前无条件执行 `rounds[-keep_turns:]`（`MODERN_KEEP_TURNS = 6`）。逐站点击确认的短轮次（每轮仅数十 token）迅速挤出前序关键约束原句。 | 刚聊了 7–12 轮，上下文预算还剩近一半，前几轮定下的核心前提就已被挤出原文窗口。 |
| **F2** | 会话 `7b738ec2`（4 轮）：T01 生成家庭节能草案 → T02 进入可选精算补数问卷 → T03 用户回复退出词（希望直接使用当前方案）未命中跳过正则，模型反问“想直接按现有信息使用这份节能方案，还是仍要补充” → T04 用户照着反问原句回答后，落入 `router.py:216` 无 hints 更新拦截，再次反问“你希望修改哪项家庭信息”。 | 1) `src/agent/energy/intake.py:_SKIP_PATTERN` 缺少“直接使用 / 按现有信息使用 / 不补充了 / 先用现有方案”等自然退出表达；<br>2) `DialogStateMachine._draft_response` / `_clarification_answer` 未承接节能澄清轮对“按现有信息使用方案”的正面回复。 | 智能体刚问完二选一确认，用户原样回答却被当成“未指明修改项”，上下文自相矛盾导致会话中断。 |
| **F3** | 会话 `c1acad0e` T01→T02：T01 查询市内路线后，T02 用户补充单轮出行方式排除约束（如当日不想采用某种方式），被 `router.py:220` 拦截并回复“你希望修改行程的哪些安排？我会保留原行程”。 | `TravelHarness` 与 `ScopedBeliefStore` 已支持 `excluded_modes()`，但 `src/agent/travel/state.py:continuation_demand()` 未识别活动路线任务上的否定交通方式约束，且未支持“路线终点顺延为多日游”（如“玩两天”）的上下文衔接。 | 路线规划完紧接着说“今天不想骑行”或“在那边玩两天”，系统无法承接上一轮路线上下文。 |
| **F4** | 会话 `c1acad0e` T15–T18：同一会话 T03–T07 已完整回答过同一目的城市的出发日期、出发车站、住宿方式；T15 再次发起同城两日游时，系统重新从第 1 题追问 4 轮。 | `src/agent/routing/task_context.py:advance_task_context()` 在 `explicit_new` 创建同会话新行程信封时完全丢弃同会话上一份同城 `request_state` 中用户已显式提供的公开出发地、日期与住宿偏好。 | 同一对话窗口里重排同城行程，像第一次认识用户一样把 4 个问题重问一遍。 |
| **F5** | 会话 `dd949f17` T04→T05（取消）→T06 & `c1acad0e` T19：T05 点击“自由组合”后流式取消，但 `_handle_travel_intake` 已提前将 `trip_style='flexible'` 落库并弹出 `travel_intake`；T06 用户改点其他旅行风格（如“改选……”），未被识别为风格切换，仍按 `flexible` 执行导致双日 `0/0` 景点；另 `c1acad0e` T19 模型漏生成第 1 天景点，`parse_proposal` 未要求全量覆盖 `1..duration_days`。 | 1) `src/agent/travel/styles.py:choice()` 未识别“改选 / 换成 / 选 + 风格名”；<br>2) `src/agent/travel/itinerary.py:itinerary_turn()` 在未确认站点阶段未承接旅行风格改选指令；<br>3) `src/agent/travel/proposal.py:parse_proposal()` 在 `allowed_days is None`（首轮全量提案）时允许缺失某天，导致空天直接流向下游。 | 取消一次生成后改选风格，行程变成 0 景点空壳；或首轮生成出现“第 1 天 0 景点、第 2 天 3 景点”。 |
| **F6** | 会话 `a087199e` T12（最终确认态）：即使包含待发布的 `experience1222`，确认态 `choice_stage` 已结束，`directions_only=False`，`presentation_snapshot` 投影体积仍达 `776,648 B > 524,288 B`（512 KiB），触发 `omitted_size_limit`。其中每条候选路线同时存储 `geometry_segments` 与完全等价的 `polyline = ';'.join(geometry_segments)`（仅跨城自驾单条即重复 `150.7 KB × 2 = 301.4 KB`）。 | `src/agent/travel/presentation.py` 在快照超 `512 KiB` 时未对完全等价的 `polyline == ';'.join(geometry_segments)` 做无损去重；`experience1222` 虽能降级回读 `public_days`，但损失了首程与完整报告直取能力。 | 完整确认的多日游刷新页面或追问报告时，完整路线快照因重复几何字段超 512 KiB 被整包丢弃。 |
| **F7** | 跨会话长期记忆审计（`cognitive_memory.db`）：`user_memory_summary` 已演进至 `version=26`，但全部 14 段线上会话 `memory_recall.tier0_active` 均为 `False`；且 `episodic_memories` 中里程碑摘要仅为 9 字泛化标签（“已确认低碳出行方案”），不含公开城市/天数/方式且 `topic_key` 为空。 | `src/memory/codex_memory.py:_prompt_summary()` 仅查询 `pinned=1` 或同域 `soft_preference`，忽略近期同域决策里程碑；`capture_turn_memory()` 写入里程碑时未提取公开非隐私的方案特征标签。 | 跨会话长期记忆虽然落了库，但新开会话时 Tier-0 核心记忆摘要始终未激活，里程碑也缺乏具体记忆信息量。 |
| **F8** | 工作区 `experience1222` 已完成本地设计的 7 项会话体验缺陷（逐站确认重复 410 字跨城首程抬头、待用户确认态被标为 `partial`、单站替换清空其余站停留时长、“这一站换成 X”自然指代、“我要去某城”单次分流提问、“它/前者/第 X 天第 Y 站”上下文指代解析）。 | 相关 13 个文件仅存在于工作区与 `.dev-run/experience1222/`，尚未切换至线上生产进程（当前线上仍为 `20261222-013110-1b2f34`）。 | 线上环境仍复现 `a087199e` 中的长抬头刷屏与指代追问失灵。 |

---

## 3. 技术方案设计

### 3.1 自适应满预算原文轮次保留（`src/agent/context_compactor.py`）
- 在 `prepare_history()` 的现代预算分支（`budget >= MODERN_HISTORY_BUDGET_TOKENS` 即 `4800` 且 `keep_turns <= MODERN_KEEP_TURNS` 即 `6`）：
  - 以 `MODERN_KEEP_TURNS = 6` 为保底轮数，向更早轮次自适应扩展保留窗口（上限 `MAX_ADAPTIVE_KEEP_TURNS = 16` 轮）：只要新增保留的完整轮次加上剩余更早轮次所需的 `summary_budget`（若已覆盖全部轮次且无 `prefixes` 则 `summary_budget = 0`）不超过 `budget`，就继续将该历史轮次完整保留在原文窗口内，不提前折叠。
  - 仅当总 token 真正逼近 `4800` 预算或轮数超过 `16` 轮时，才将溢出的早期轮次送入 `_extractive_summary()` 生成结构化摘要。
  - 同步更新幂等守卫条件（允许已压缩消息在 `<= MAX_ADAPTIVE_KEEP_TURNS` 且总 token `<= budget` 时保持幂等）。
  - 严格保留 `budget < 4800` 及传统 `keep_turns=3` 分支原逻辑，确保既有单测契约零破坏。

### 3.2 家庭节能补数退出与澄清承接（`src/agent/energy/intake.py`、`src/agent/routing/state_machine.py`）
- 扩展 `src/agent/energy/intake.py` 的 `_SKIP_PATTERN`，覆盖：
  - `直接(?:按现有信息)?(?:使用|用)(?:这份|当前|现有)?(?:家庭节能|节能)?(?:方案|计划|草案)?`
  - `按现有(?:信息|条件|资料)(?:直接)?(?:使用|出方案|用)?(?:这份|当前)?(?:家庭节能|节能)?(?:方案|计划|草案)?`
  - `(?:先)?不补充(?:精算信息|信息|了)?`、`先按现有(?:信息|方案)(?:来|用)`。
- 在 `DialogStateMachine._draft_response()` 与 `_clarification_answer()` 中：
  - 当处于 `energy` 域澄清轮（`previous.act == 'clarify' and previous.domain == 'energy'`）或草案态（`energy_plan_stage == 'draft'`）时：
    - 若用户明确表达“直接使用 / 按现有信息使用这份节能方案 / 先用当前方案”，直接路由为 `Demand(domain='energy', act='plan', intent='energy_planning', relation='continue', rule='energy_use_existing_draft')`（若含“确认/生成报告”则走既有确认分支），不再落入“你希望修改哪项家庭信息”的错误反问；
    - 若用户在澄清轮回答“仍要补充 / 继续补充精算信息”，路由至 `energy/update`（`intake_opt_in`）。

### 3.3 出行路线否定方式续接与“路线 → 多日行程”平滑转场（`src/agent/travel/state.py`、`src/agent/routing/state_machine.py`）
- **路线/行程否定方式约束续接**：
  - 在 `src/agent/travel/state.py` 新增 `has_mode_exclusion(text)`（排除 `noncommittal` 与疑问句后，识别 `(?:今天|这次|这趟|现在|下雨|太热|太冷)?(?:不想|不要|别|不考虑|排除|去掉)(?:坐|乘|骑|开|走)?(?:骑行|骑车|共享单车|单车|步行|走路|公交|地铁|公共交通|自驾|开车|打车)`）。
  - `continuation_demand()` 命中 `has_mode_exclusion(text)` 时返回 `Demand(domain='travel', act='update', relation='continue', intent='travel_planning', rule='travel_mode_constraint')`，交由 `ScopedBeliefStore` 与 `TravelHarness` 在同一路线上下文中过滤被排除方式并重排推荐。
- **路线终点顺延为多日行程**：
  - 当活动 `travel` 信封为 `kind == 'route'` 且具有明确目的城市（如“从北京南站到南京”或“去南京”），且当前无未完成问卷时，若用户紧接输入纯游玩时长扩展（如“玩两天”“在那边待 3 天”“顺便玩两日游”），在 `DialogStateMachine._itinerary_request` / `continuation_demand` 中继承当前路线的目的城市（及已明确提供的非实时公开起点），平滑转为同城多日行程任务，不再跌落 `intent=unknown`。

### 3.4 同会话同城重排槽位继承、旅行风格改选恢复与全量提案天数守卫（`src/agent/routing/task_context.py`、`src/agent/travel/styles.py`、`src/agent/travel/itinerary.py`、`src/agent/travel/proposal.py`、`src/agent/core.py`）
- **同会话同城槽位安全继承**：
  - 在 `advance_task_context()` 创建同会话新 `travel` 行程信封时，若旧信封 `old` 归属同一 `(user_id, conversation_id)`，且新旧任务规范化目的城市一致（如均为“南京”），用户未明示“重新填 / 另一趟 / 清空条件”：
    - 仅继承旧 `request_state` 中由用户本会话显式提供（`sources[k].source in ('user_request', 'user_update')`）且新消息未覆盖、非实时定位（`origin_kind != 'current'`）的 `origin`（含 `origin_kind`）、`trip_date`、`accommodation_request`（若新天数仍 `>1`）。
    - 标记 `sources[k] = {'source': 'session_inherited', 'status': 'provided'}` 与 `envelope['session_inherited_fields']`，既免去 4 轮重复盘问，又允许用户在后续任意轮随时覆盖，绝不跨会话或写永久画像。
- **流式取消后旅行风格改选恢复**：
  - `src/agent/travel/styles.py:choice()` 支持 `('我选' + name, '改选' + name, '换成' + name, '选' + name, name)` 以及 `('自由组合', '我选自由组合', '改选自由组合', '换成自由组合')`。
  - `src/agent/travel/itinerary.py:itinerary_turn()` 与 `apply_itinerary_change()` 新增 `op='set_trip_style'`：当活动行程尚无用户已确认站点（`not model.get('confirmed_places')`）且用户输入明确的风格选择/改选短语（如“改选低碳高效城市游”“我选人文历史深度游，每晚预算350元”）时，确定性更新 `model['trip_style']`（及可选 `nightly_limit`），清空前次未确认的残缺 `proposal`/`journey`，重新按新风格生成候选景点。
- **首轮全量提案天数显式提示（保留 Loop 6 部分日容错契约）**：
  - 保留 `src/agent/travel/proposal.py:parse_proposal()` 对部分天提案标记 `unplanned_days` / `choice_stage='missing'` 的既有容错契约（确保单日编辑失败时不丢弃其他天已核验站点）；在 `src/agent/travel/handler.py` 构建生成指令时显式要求结构化 JSON `days` 数组完整覆盖 `1..duration_days` 每一天。

### 3.5 确认态行程历史快照无损几何去重（`src/agent/travel/presentation.py`、`src/server/conversation_archive.py`、`web/travel-map.js`、`src/agent/core.py`）
- **数学无损去重（绝不截断任何折线）**：
  - 在 `presentation_snapshot()` 中，当 `kind in ('itinerary', 'route')` 投影后的 JSON 字节数超出 `PRESENTATION_MAX_BYTES`（512 KiB）时，递归检查所有路线对象（`routes[*]` 与 `recommended`）：若 `isinstance(route.get('geometry_segments'), list)` 且全为非空字符串，并且 `route.get('polyline') == ';'.join(route['geometry_segments'])`，则移除冗余拼接字段 `polyline`（保留完整的 `geometry_segments` 分段几何）。实测 `a087199e` T12 快照体积从 `776,648 B` 直接降至 `455,131 B`（`< 524,288 B`），零坐标丢失、零折线截断。
- **读取端透明水合 + 前端双保险**：
  - 新增 `rehydrate_presentation(snapshot)`：在 `conversation_archive.py` 返回历史消息及 `core.py:_existing_travel_report_response()` 校验/恢复报告前，若某条 `route` 含非空 `geometry_segments` 而缺 `polyline`，自动无损还原 `route['polyline'] = ';'.join(route['geometry_segments'])`，保证后端 `check_itinerary`、HTML 报告恢复与所有既有测试契约 100% 一致。
  - 前端 `web/travel-map.js` 同步增加 `hasRouteGeometry(r)` 辅助判断（兼容 `r.polyline` 或非空 `r.geometry_segments`），并在 `recIndex` 匹配中兼容分段几何比较。

### 3.6 `CodexMemoryService` Tier-0 核心摘要唤醒与公开上下文里程碑（`src/memory/codex_memory.py`）
- **丰富公开里程碑摘要（严守隐私红线）**：
  - 在 `capture_turn_memory()` 生成 `travel_route_confirmed` / `energy_plan_confirmed` 里程碑时，仅从 `personalization` 白名单公开字段提取非敏感标签：
    - 出行：规范化目的城市（`normalize_city` 校验通过的公共城市名，绝不取私有起点或具体小区地址）、行程天数（如 `2天`）、已选旅行风格名或已确认公共交通方式（如 `已确认南京2天低碳行程（低碳高效城市游）` 或 `已确认地铁低碳出行方案`），并赋予稳定 `topic_key`（如 `milestone:travel:南京` / `milestone:travel:route` / `milestone:energy:plan`）以免同主题无限堆叠重复行。
    - 节能：提取公开优先级标签（如 `省钱优先` / `省碳优先` / `舒适优先`）形成 `已确认家庭节能方案（省电优先）`。
- **唤醒 `_prompt_summary(uid, domain)` 的近期背景参考**：
  - `_prompt_summary()` 除读取 `pinned=1` 与同域 `soft_preference` / `user_*` 偏好外，在 `TIER0_MAX_CHARS` 限额内补充最近最多 2 条同域（或全局）已确认里程碑记录，置于明确边界标题 `【近期历史记录，仅作背景参考，不替代本轮明确要求】` 下。这样老用户跨会话对话时 `tier0_summary` 真实可用（`tier0_active=True`），且严防历史记录冒充本轮指令或实时事实。

### 3.7 合并并验证 `experience1222` 待发布体验修复
- 将工作区已准备并通过预检的 `experience1222` 13 个文件纳入本次统一候选发布范围，一并解决：
  - 逐站确认阶段不重复刷屏 410 字跨城首程文案；
  - 待用户选站/补槽位运行标记为 `waiting_user` 而非异常中断 `partial`；
  - 单站替换保留同日其他站 `stay_minutes`；
  - 支持“这一站换成 X”、单城市“我要去 X”分流追问、以及“它 / 前者 / 第 X 天第 Y 站”上下文指代解析。

---

## 4. 变更文件清单（基于线上基线 `20261222-013110-1b2f34`）

1. `src/agent/context_compactor.py`（自适应满预算轮次保留）
2. `src/agent/energy/intake.py`（节能补数自然退出表达扩展）
3. `src/agent/routing/state_machine.py`（节能草案/澄清直接采用承接、路线顺延多日游转场）
4. `src/agent/routing/task_context.py`（同会话同城显式公开槽位安全继承）
5. `src/agent/routing/references.py`（上下文指代消解模块，含 `experience1222` 新增）
6. `src/agent/travel/state.py`（路线否定交通方式约束续接、路线转多日行程补丁）
7. `src/agent/travel/styles.py`（识别“改选/换成”旅行风格）
8. `src/agent/travel/itinerary.py`（未确认站点阶段旅行风格改选恢复 + `experience1222` 站点进度与单站替换）
9. `src/agent/travel/handler.py`（全量天数生成指令强化 + `experience1222` 逐站极简提示）
11. `src/agent/travel/intake.py`（同城会话继承提示兼容 + `experience1222` 单城市提问）
12. `src/agent/travel/time_bound.py`（`experience1222` 单站编辑保留其他站停留时长）
13. `src/agent/travel/itinerary_plan_check.py`（`experience1222` 公开分日快照校验）
14. `src/agent/travel/public_plan.py`（`experience1222` 归档分日地图回读）
15. `src/agent/travel/presentation.py`（超 512 KiB 快照无损几何去重与透明水合 + `experience1222` 选择态首程精简）
16. `src/server/conversation_archive.py`（历史快照透明水合 + `experience1222` 公开分日回退）
17. `src/agent/run_context.py`（`experience1222` `waiting_user` 完成态）
18. `src/agent/core.py`（历史报告恢复水合、同会话槽位继承衔接 + `experience1222` 指代接入）
19. `src/memory/codex_memory.py`（Tier-0 摘要近期里程碑唤醒与公开特征标签丰富）
20. `web/index.html`（静态资源版本号更新与 `experience1222` 状态文案）
21. `web/travel-map.js`（兼容 `geometry_segments` 渲染判断 + `experience1222` 首程展开交互）

---

## 5. 验证矩阵与回退预案

### 5.1 隔离候选环境验证（零生产库写入、零外部付费调用）
1. **专项回归测试**（新增 `tests/test_context_optimization_20261223.py` 并联合 `tests/test_experience1222.py`、`tests/test_references1222.py`、`tests/test_reference_contract1222.py`）：
   - 12 轮短槽位对话在 `4800` token 预算下保留全部 12 轮原文（`folded_message_count == 0`），超预算对话仍正常折叠摘要；传统 `1600` 预算 / `keep_turns=3` 测试全绿。
   - 节能补数中输入“直接使用”及澄清轮输入“按现有信息使用这份节能方案”直接回到节能草案，不再循环反问。
   - 市内路线后输入“今天不想骑行”命中 `travel_mode_constraint` 续接；输入“在那边玩两天”平滑转为同城 2 日游。
   - 同会话第 2 次输入“我要去南京两日游”自动沿用本会话刚提供的出发地/日期/住宿，不重复盘问 4 轮；跨会话或换城市（如改去杭州）绝不串槽。
   - 流式取消 `flexible` 后输入“改选低碳高效城市游”成功切换 `trip_style='compact'` 并重排景点；首轮模型漏生成第 1 天时被 `parse_proposal` 拦截并触发修复。
   - `776 KB` 确认态行程经 `presentation_snapshot` 无损去重后 `< 512 KiB`，`rehydrate_presentation` 还原后与原 `polyline` 逐字节完全一致，报告追问可直接恢复。
   - `CodexMemoryService` 确认行程/节能方案后写入带公开城市/天数/方式的里程碑，跨会话 `recall_for_turn()` 返回 `tier0_active=True` 且严守非指令提示边界。
2. **全量既有契约回归**：
   - 运行多轮上下文、记忆连续性、出行问卷/日程/快照/报告、节能问卷/草案、路由状态机及 `AGENT_COMPANY` 双模式测试套件。
   - 运行 Headless Edge / Node UI 测试套件（桌面端 + `390px` 移动端视口）。

### 5.2 受管上线与一键回退预案
- **发布方式**：新建 `scripts/publish_context1223.py`，严格从 `.public-run/releases/20261222-013110-1b2f34` 复制 685 个基线文件并仅覆盖上述白名单文件，生成新 release 目录与 SHA256 清单。
- **切流前守卫（Preflight）**：确认当前活跃流式运行与后台 `agent_runs` 为 0；对 `data-prod/` 下全部 SQLite 数据库执行在线热备并通过 `PRAGMA quick_check = ok`。
- **切流后双端核验（Verify）**：同时对 `http://127.0.0.1:8001` 与 `https://greenagent.top` 校验首页、`/api/ready`、静态脚本 SHA256、鉴权端点 `401` 守卫及进程零异常重启（保留端口 `8001`、命名隧道、DNS 与 `data-prod`）。
- **一键回退（Rollback）**：保留上一稳定版本 `.public-run/releases/20261222-013110-1b2f34` 及切流前数据库热备；若任何线上探针未达 `all_ok=True`，立即执行 `python scripts/publish_context1223.py rollback` 在 30 秒内切回 `20261222-013110-1b2f34`。
