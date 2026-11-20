# 第48轮：取消控制异常不能被出口检查替换

2026-11-06，Asia/Shanghai。先读四份入口文档，续接第47轮；当前run应用计数2/3，保留回退余量，本轮仅本地实现/隔离验证，无发布或受管控制。A03继续第19/37/46轮的取消原异常和真实资源生命周期合同。

## 实证依据与范围

provider_attempt、llm_transport_attempt、checked_llm_call及BoundedToolRuntime.execute在finally中无条件checkpoint；即使已经观察到asyncio.CancelledError/JobCancelled/KeyboardInterrupt/SystemExit，出口若观察到另一个取消或过期，仍会覆盖原对象。checked_async_llm_call只单列原生CancelledError，另三种控制异常仍会被替换。第46轮修命令和传输分类，没有改变这些边界。

只修改`src/agent/provider_runtime.py`与`src/agent/tool_runtime.py`。边界已观察到上述四种**实际类型**时bare raise原对象，跳过该边界重复出口检查；不按名字猜、不转换成JobCancelled，不吞SystemExit/KeyboardInterrupt。正常返回仍必须出口checkpoint拒绝迟到结果；普通业务/传输错误和RuntimeLimit仍按原出口检查及首次预算停止优先级处理。既有asyncio调用方等待与future轮询在取得原异常之前的检查顺序不变，不能声称对尚未观察到的工作线程异常有全局优先级。

provider两个contextmanager及同步decorator用显式try/except/else，异步decorator扩原控制异常except；工具runtime只在已有等待区域记录是否正在传播控制异常，并以此决定finally是否重复checkpoint。工具提交失败/容量占用/完成回调/实际future退出回收、原生TimeoutError→TOOL_TIMEOUT旧合同不改。异常发生不代表底层SDK被强杀，取消期间的真实资源和预算快照保持。

不改Run预算值、模型/provider参数、重试/排序/阈值、schema、身份/幂等/版本提交、现有任务/画像/Wiki/地图或历史。RunContext/CommandLedger仍是原状态归类者；只让它们收到原控制异常，不在provider层新增持久写入。

## 验证与候选

先留至少两个真实修前失败：有取消事件的contextmanager原生取消被换成JobCancelled、同步出口过期把原控制异常换成RUN_DEADLINE。扩展四异常×边界×停止场景矩阵，比较对象identity；普通同名伪CancelledError/ValueError/TimeoutError及晚成功仍须被原取消/预算拒绝。使用确定性时钟、Event、已完成的真实Future/实际线程池；不靠睡眠猜测竞态。工具测试区分已观察异常与轮询前尚未观察异常，后者不改优先级。

真实RunJournal/CommandLedger合成库验证取消仍cancelled、终态原编号不重放、KeyboardInterrupt/SystemExit仍failed并原样外抛、晚成功不发方案。原预算停止、HTTP/LLM重试、async取消、tool资源、持久取消和第46轮分类回归保持，所有库/账户/响应合成、外连阻断；无新真实模型或地图请求。

以第47轮实际release构建**本地累计架构测试候选**，覆盖已有73个受跟踪源中的同两源改动，冻结其余71源；测试需要完整Run依赖，不能称两源可直接发布。完整Run候选用root已有main，不把第47轮仅适用于旧执行器的startup拒绝块错误套入新执行器；此差异显式列出且不部署，不自动证明新的启动协议/发布闭包已完成。排除data/reports/logs/DB/.env和生产原始材料，保留第25轮公共codec测试夹具。按影响面跑新合同和既有相关模块，不用重复全套次数包装成果。

## 发布边界、回退与留痕

生产第47轮main/manifest、启动拒绝helper、第46轮取消源和5保护SHA保持；仅读状态文件，不追加监听族复核、真实服务/浏览器尝试或进程控制。当前只有一次app加载，不发布、不改计数/新维护、不重复D2询问；待完整可审候选及具体维护流程后另行处理。

本地撤销仅恢复本轮两源before快照，不改其他dirty或任何持久记录。结束写operations、PROJECT_MEMORY和A03台账，区分本地已实现/已验证/未部署；保存真实红测试及最终命令/结果/源SHA。完整停写/目标协议闭包、任务质量、Jev/检索先审、新真实载荷预算、地图安全控制台与自然人测量仍待，11项/automation ACTIVE。
