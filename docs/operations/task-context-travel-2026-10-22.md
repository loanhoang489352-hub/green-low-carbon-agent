# 会话任务与出行解析专项实施记录

日期：2026-10-22。依据[实施方案](../design/profile-context-implementation-2026-10-22.md)。本专项已实现并完成隔离回归，未自行部署、修改生产业务库或操作真实用户会话。核心编排由主集成任务负责。

## 实际改动

- 新增`src/agent/routing/task_context.py`：在会话state JSON内保存按domain区分的task_id、version、原目标、顺序更新和状态。原目标不被数字槽位回答覆盖；新显式计划创建新身份并递增版本；取消后不重放。状态持久化绑定account+conversation，拒绝把已绑定任务复制到另一账户/会话。
- `routing/demand.py`在advance_state推进envelope，save绑定scope；`state_machine.py`的继续命令恢复原目标，明确“补充精算信息”等opt-in进入update，多日目的地行程确定性进入travel分支。`routing/__init__.py`导出恢复/提示/状态接口。
- 新增`src/agent/travel/request.py`纯解析模块：先分行程/导航，再提取起终点；支持中文逗号和运输分句、天数及到达后城市提示。明确家、当前位置、具体地点和缺出发地四种状态；不把家/缺失出发地替换为当前GPS。解析结果是文字线索，不是经地图核验的地址。
- `memory/working.py`的set增加可选conversation_id；prompt读取默认过滤旧的未绑定任务焦点，并仅展示本会话已绑定焦点，保留账户确认事实。`llm/client.py`把工作资料明确为数据，当前用户要求及新更正优先。
- `agent/graph/nodes.py`同样传cid到工作记忆读取，并装配本会话任务资料；`cache/query_cache.py`指纹包含task_envelopes。Graph/cache补充基线在`.dev-run/profile-context-20261022/baseline/task-context/`，范围已先补实施方案；cache基线取与修改前SHA一致的既有release文件。
- 新增`tests/test_task_context_20261022.py`、`tests/test_travel_request_20261022.py`；旧`test_understanding.py`的通用“当前画像”重放断言改为原任务文本，P4-H注入测试改为显式绑定本会话，保留原有内容断言。没有降低身份隔离或隐私验证。

接口：`task_message(state, domain, fallback='', user_id=..., conversation_id=...)`只恢复原goal；后续补充保存在`task_prompt_message`的有标识资料封装中。重放原goal不应被再次当新用户自述挖掘并覆盖已更新的事实。`set_task_status`支持active/paused/completed/cancelled，资料与确认画像独立。

## 实际验证

环境：Windows、Python3.14.3、pytest9.1.1；DATA_DIR分别指向`.dev-run/profile-context-20261022/task-tests-data`和`task-regression-data`。`LLM_MOCK=true`、`JEV_ROUTING_MODE=off`、`UNDERSTANDING_MODE=rules`。没有真实模型推理、地图API或网络请求；持久化用临时SQLite、JSON快照，用合成账户。

首次新专项：32条中27通过、1失败、4环境fixture错误。失败为无城市“请安排三日游”被错误提取城市“安排”，已修正泛化动词清理；fixture错误是沙箱默认临时目录无法创建，改用项目下独立basetemp解决。之后32条全过。

相关旧183条首次179通过、3 opt-in跳过、1旧断言失败；失败要求恢复通用“当前画像”短句，与新原目标契约冲突，已如上改为准确断言。新增Graph受控装配验证后，最终命令：

```powershell
$env:DATA_DIR='D:/green-agent/.dev-run/profile-context-20261022/task-tests-data'
$env:LLM_MOCK='true'
$env:JEV_ROUTING_MODE='off'
$env:UNDERSTANDING_MODE='rules'
& .\.venv\Scripts\python.exe -m pytest tests/test_task_context_20261022.py tests/test_travel_request_20261022.py tests/test_understanding.py tests/test_daily_action_routing.py tests/test_multiturn_task_repair.py tests/test_multiturn_context_contract.py tests/test_p4h_working_memory.py tests/test_context_compactor.py -q --disable-warnings --maxfail=5 --basetemp .dev-run/profile-context-20261022/task-pytest-final-1
```

结果：**213 passed、3 skipped，共216条**。其中新增33条全过。覆盖12次补充后原目标/版本不丢、SQLite重载、跨账户/会话拒绝、取消/继续、工作焦点在JSON恢复后仍隔离、显式opt-in、行程/点到点/家的地址/主动当前位置/缺失位置，以及真实Graph响应method在替身模型下接收同会话任务资料。未将这些工程回归称为真实对话总体正确率。

## 限制和交接

- 解析器是保守规则，未知地址仍须工具消歧；一般行程不强求精确GPS，也未核实时景点/时刻/价格。它不是通用自然语言地理解析模型。
- task_prompt_message装配属于工程上下文契约，不证明模型在所有长更新和冲突约束下均遵守。核心退出/暂停/补问/新会话接入需要主任务集成验证。
- 未更换LLM、Embedding或检索参数，未训练，未扩先导评测集；没有发布结果。回退为恢复本次明确文件基线并停用新增接口，不回滚新写入确认事实；实际发布回退由主集成记录。
