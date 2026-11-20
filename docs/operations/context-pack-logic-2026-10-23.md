# ContextPack 与任务选段实施记录（2026-10-23）

状态：子任务已实现并隔离验证；主入口集成、联合回归和生产发布由主任务记录，本记录不代替发布证明。依据[逻辑优化实施方案](../design/logic-optimization-2026-10-23.md)，未修改模型、embedding、检索K、生产配置或用户数据。

## 实际改动

- `src/agent/context_pack.py`：新增纯函数 `build_context_pack(...)`，返回 `ContextPack.messages()` 与无私密原文的 `summary()`。接受任务标准role/content字典、画像投影、按范围读取的工作记忆、长期召回、Wiki标准消息和公共证据。原role被解包为JSON数据，不作为额外执行指令。无数据库读取、模型调用或持久化副作用。
- 总上限默认16000序列化字符；任务/画像/工作/长期/Wiki/公共知识分项4800/2800/2200/1600/1800/2200字符，均包含来源元数据和资料说明。字符上限不等同token预算。过长资料返回显式截断或省略标记，最终每条数据JSON保持有效。
- 画像预算不足时先去除`confirmed`/`estimates`中的重复裸值，使用`fact_evidence`整字段投影；选中的数值记录完整保留其status、estimated、period、source、confidence、单位、修订和时间。不能容纳整个字段则省略该字段，记录`omitted_fields`，避免留下数值却丢失约数或未知状态。未知/跳过、估算事实优先于精确事实；该策略是有界提示投影，不改变主画像。
- 公共知识保留evidence_status/source/source_url/title，明确verified_current、historical/verified_historical、source_linked、unverified的使用限制。未知或未标注的等级按unverified处理，不据此支撑具体数值或现行政策。
- 提示明确允许结构化确认字段及标记estimated的估算字段按对应精度计算；估算须说明假设/区间，不升级为精确值，unknown/skipped不能擅自补值。不会把全部约数排除在粗算之外。
- `src/agent/routing/task_context.py`：`task_prompt_message`默认总4800字符，可指定至少768字符预算；原目标和最新更正优先，按时间顺序输出最新选段，显式标注`omitted_count`、原总数和截断情况。原任务更新数组保持完整，不因模型预算删除历史。超长目标含头尾节选及截断标记。
- general/unknown追问仅选择同账户同会话的当前active任务，不自动恢复paused任务；多个active且无法确定当前域时不猜测。明确指定域的旧resume路径仍可读取paused资料。cancelled/completed不重放，原账户/会话绑定检查保留。
- 共享pack存在canonical `fact_evidence`画像时，仅去除现有WorkingMemory reader固定格式的`- profile.confirmed: `整行。该行原先在reader内按200字符切断，可使旧裸值绕过证据投影；其余工作任务和普通句中提及该key的内容保留。没有canonical画像时不删除该记忆；去重数量记录在无原文的summary中。

## 验证

环境：Windows，项目venv Python 3.14.3，pytest 9.1.1。数据和临时目录分别设置为`.dev-run/logic-optimization-20261023/context-pack-data`和`context-pack-temp`，`LLM_MOCK=true`。全部夹具为合成资料，无真实账户、定位、密钥或外部请求。

联合执行（下述工作记忆去重补充前）：

```powershell
$env:DATA_DIR='D:\green-agent\.dev-run\logic-optimization-20261023\context-pack-data'
$env:TEMP='D:\green-agent\.dev-run\logic-optimization-20261023\context-pack-temp'
$env:TMP=$env:TEMP
$env:LLM_MOCK='true'
& .\.venv\Scripts\python.exe -m pytest tests/test_context_pack_logic_20261023.py tests/test_task_context_20261022.py -q --basetemp .dev-run/logic-optimization-20261023/context-pack-pytest-9
```

结果：**30通过，0失败**。其中17项新专项覆盖200次更新保留原目标/最新更正和存储不变、转义字符导致的序列化膨胀、长标识符与最小预算、账户/新会话/暂停/取消边界、六类资料、约数完整证据原子保留、完整JSON、有界长度、角色注入文本仍为数据、无私密摘要和输入不变。旧任务/工作记忆13项也通过，Graph接入断言由主任务按ContextPack新合同更新。

最终补充的工作记忆去重专项及粗算提示断言后，执行相同隔离环境下`pytest tests/test_context_pack_logic_20261023.py -q --basetemp .dev-run/logic-optimization-20261023/context-pack-pytest-10`，**19通过，0失败**；新增两项验证只删除固定重复行、普通用户句子保留，以及去重后无空工作记忆节。未因这两项局部补充重跑没有变化的旧组，联合主任务将统一回归。

初次专项发现1024字符预算下转义长目标占满空间，最新更正未进入选段；修正为先预留最新更新空间，再按实际JSON长度收缩。另增加长标识符/版本的最小预算案例，修正极短截断标记长度和尾部保留边界。最终重跑通过，未放宽存储隔离或原始事件保留要求。

## 主集成只读复核与局限

复核`core.py`、`response.py`、`llm/client.py`和`graph/nodes.py`时，向主任务报告了空画像时WM/Wiki仍取画像内user_id、Graph以非空WM作为LLM门槛、普通知识字符串缺少结构化来源三项接入问题。最后只读复核确认三项对应代码已修正；真实模型messages验证由主任务统一完成。另报告旧行程路径把静态应用策略通过working_memory传递，新资料合同会降低其指令地位，由主任务处理该兼容点。本子任务未独自发布。

共享helper拒绝显式所有者冲突，但无法从无标识的字符串证明其账户归属；调用方必须继续使用按账户/会话限定的reader。资料声明及JSON引用减少指令与数据混杂，但不构成模型永不受提示注入影响的保证。预算内的选段可能省略早期限制，省略数量会明确显示；完整历史仍可通过原状态存储审查。此处测试证明合同和边界，不代表真实多轮问答准确率或长期网络可用性。

回退仅恢复主任务保存的本次代码基线；不删除或回写生产任务历史、画像或记忆。PROJECT_MEMORY索引和联合部署状态由主任务统一更新，避免协作同时覆盖总索引。
