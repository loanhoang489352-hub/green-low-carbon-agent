# 工具逻辑优化专项实施记录（2026-10-23）

状态：代码已实现、隔离专项回归通过；本协作任务未部署，生产发布以主集成记录为准。

依据：[主实施方案](../design/logic-optimization-2026-10-23.md)第 3 项及[工具合同细化](../design/tool-runtime-logic-2026-10-23.md)。基线由父任务保存在 `.dev-run/logic-optimization-20261023/baseline`；未重置现有工作、未写生产数据。

## 实际改动

- `src/agent/tool_dispatcher.py`：权限检查异常返回 `PERMISSION_UNAVAILABLE`；额外参数、类型/数值范围/嵌套字段、内部权限字段校验先于执行，自定义 validate 拒绝或异常亦不执行。画像相关工具的 user_id 必须取服务端上下文。travel_planning 的 city/location 强制可信来源；weather_query 的 city 作为查询目标保留。仅向声明消费身份或已登记隐式上下文的工具注入必要字段，避免将权限、密钥或定位全包发给插件/MCP。家庭规划嵌套身份与委托级别绑定；预览模式阻止已有画像和行动写入口，包含大小写操作名。未改 `tool_permission.py`、旧 `tools/executor.py`。
- `src/agent/tool_runtime.py`：共享 4 槽线程池、无等待队列、ContextVar 继承。等待超时仍占用执行槽，至真实退出归还；不自动重试。ReAct默认120秒软截止、最多8个工具尝试，模型预算 `max_steps + 3` 覆盖反思/修订/收尾。超预算不启动新操作，超时后同名工具在本轮不重复启动。
- `tests/test_tool_runtime_logic_20261023.py`：36个合成回归，验证权限异常、伪造身份/位置/权限参数、模式写保护、严格插件/MCP兼容、线程槽位、ContextVar与整轮预算。
- `/tool` 和 `/api/agent/react` 的可信ctx集成由父任务维护，并已加入碳工具原有路由测试，防body冒充。

## 验证

隔离环境：Windows、Python 3.14.3、pytest 9.1.1；`DATA_DIR` 指向 `.dev-run/logic-optimization-20261023/tool-runtime/data`，TMP/TEMP 指向同级tmp，`LLM_MOCK=true`。没有调用真实模型或外部工具。

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_tool_runtime_logic_20261023.py tests/test_tool_permission.py tests/test_chat_context_trace.py tests/test_travel_truthfulness.py tests/test_carbon_tools_accounting.py tests/test_p6s17_react_agent.py -k 'not test_server_running and not test_agent_react_endpoint' -q --basetemp=.dev-run/logic-optimization-20261023/tool-runtime/tmp/pytest-final
```

结果：**92 passed、3 deselected、4 warnings**。3项旧HTTP活服测试主动排除，未调用本机生产端口；4条为既有家庭规划 `datetime.utcnow()` 弃用警告。输出保存在 `.dev-run/logic-optimization-20261023/tool-runtime/pytest-final.txt`。首次58通过/1失败是旧路由测试严格要求ctx仅含user_id，父任务更新为核验新增可信字段后通过；没有通过删安全断言掩盖失败。

## 局限与回退

软截止仅约束新调用启动及工具等待。已经运行的Python工具线程/模型SDK请求不能强杀，仍遵循各自网络超时；工具超时状态明确可能仍在执行。并发槽有界不等于持久队列/重启恢复或全系统费用上限。

JSON校验覆盖类型、必需字段、顶层额外字段及常见嵌套/边界/枚举/组合约束，不是完整JSON Schema解释器；任意业务对象的语义与来源仍由工具校验。未知插件/MCP尚未建立全套副作用风险登记，不能据此宣称所有插件均满足预览无写。保留既有高风险默认阻止策略，未增加“模型传confirmed即可执行”的后门。

回退恢复本次dispatcher基线并移除新增runtime的发布引用，不回滚数据库或10月22日前其它修复。主任务负责更新PROJECT_MEMORY/联合操作日志及公网部署状态。

## 对主集成提交逻辑的独立只读复核

工具专项完成后，按父任务要求复核STM/core新增逻辑；未修改其它归属文件。两表事务使用默认SQLite事务模式下的连接上下文，消息缓存仅在提交后发布，未发现该事务本体的实质回滚问题。发现并已交由父任务处理的集成边界：LangGraph两节点仍分别写用户/助手消息，助手单写失败后的wrapper整轮补写会重复用户消息；wrapper追加画像失败提示后可能与Graph已写文本不匹配而重复整轮。旧DialogueState逐条迁移及基础chat的分开U/A写入仍可能半轮提交；画像失败提示未像会话保存失败提示一样追加到已启动的流式输出。父任务后续修复与最终验证应以联合记录为准，本段是审查时点发现，不能当作修复验收。
