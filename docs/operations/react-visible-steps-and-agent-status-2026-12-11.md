# 短期记忆、Function Calling 与 ReAct 显式化核查记录

日期：2026-12-11。对应[设计](../design/react-visible-steps-and-agent-status-2026-12-11.md)。

## 只读发现

- 短期记忆 `src/memory/short_term.py`：SQLite 会话 JSON 归档保存 role/content/timestamp/metadata；会话元数据保存 owner、消息数、创建与最后活动时间。热缓存最近 50 条，工作窗最近 5 轮，归档保留 180 天且单会话 16 MiB 容量门禁；归档与模型输入压缩是不同对象。助手 metadata 可带报告展示快照/命令回执/公开行程引用。当前 Codex 开发聊天并非此应用归档，不可声称它已被 Agent 保存。
- Function Calling：`llm/client.py` 透传 OpenAI 兼容 tools 并解析 tool_calls；`tool_dispatcher.py` 校验暴露工具、参数格式/schema、业务规则、权限与预算，再以受限运行器执行，结果作为 role=tool 回传。`core.py` 仅在 `USE_REACT` 且 advise/greet 时进该循环；出行/节能仍走领域阶段。`max_steps=4`，不等于全 Agent 统一自治工具规划。
- 2026-12-09 只读取证试点已发布到受管 release，当时回执 `d94185bf19744554add3a7f972175179`、853 文件、849 非目标未变、19 私库备份、回退 0。其本质是酒店与公开阅读两个固定、无 LLM 的只读专员；5% 稳定哈希开关。上轮发布后本地 `handler.py`/`itinerary_plan_check.py` 的追加修改尚未重新发布。

## 本轮实施与验证

- 按设计在 `src/agent/tool_dispatcher.py` 加公开的结构化 ReAct 阶段：工具范围、模型选择、工具观察、收尾决策及步骤上限。记录工具名、步数、结果码，不写原始参数或模型私有推理。
- 新合成测试 `tests/test_react_visible_steps_20261211.py` 与旧 function-calling 六项纯单元测试合计 7/7 通过。另运行整份 `tests/test_p6s17_react_agent.py` 时，旧 HTTP 项因未登录调用返回 401（旧断言要求 200）而停下，后续项未执行。该项不能算新轨迹回归；鉴权相关测试需另行更新。仅本地实现，未发布 ReAct 代码。
- 2026-12-09 行程试点留存测试：新增行程合同与取证专项、旧近期行程等 44 项通过；旧 484 项出行回归在当前受管 release 源码与工作区均为相同 37 失败，主要涉及旧测试直接期望进入行程、而当前先询问住宿等条件。跨领域开发者回归 6 案例×3 轮 18/18 通过，测试进程 P95 13372 ms，非用户可见延迟，非独立留出集。未测真实模型/地图 200 人负载。

## 当前服务与部署状态

2026-12-11 只读 `python scripts/public_server.py status` 返回 `stopped`、`supervisor_alive=false`、`local_ready=false`；上轮历史 ready200 不代表此刻在线。尝试既有受管 `start` 返回新 run 处于 starting，但随后状态回到旧 `stopped`；公网 `/api/ready` 超时/HTTP 000。`supervisor.log` 最近连续记录 tunnel `no_ready_connections` 和 `process_exited`，现有证据不能单凭日志确定完整根因。本轮未把新 ReAct 代码加入 release、未宣称其上线；没有修改生产业务数据库。新的子任务仍处于上轮已发布但当前服务不可用的状态。

回退：新 ReAct 显示仅本地未发布，停用无需生产回退；上轮试点如恢复服务后需立即关闭，可将 `.env.prod` 中 `GREEN_AGENT_READONLY_SUBAGENTS` 设 0 并按受管流程重启，或依上轮受管回执进行代码回退。下一步先定位受管 supervisor/隧道启动失败，再执行限定目标发布与公网验收；用未参与开发的出行任务做独立质量对照后才扩大 5% 试点。原始用户对话、位置和密钥均未进入本记录。
