# 第54轮：受管应用重载预算必须可核验

日期：2026-11-09。承接第52轮坏STATE守卫候选与第53轮归档TTL一致性。状态：设计；完成结果另记operations。

结果：隔离候选已实现，2真修前红/42新+116旧=158全过无跳过，15证据核验；实际控制器/监督器未加载、STATE未恢复。详见[实施记录](../operations/agent-managed-restart-budget-loop54.md)。

## 依据与独立目标

本轮已读取PROJECT_MEMORY、loop方案、11项审查、进度台账和前序实施记录。生产受管STATE可信恢复仍待，实际控制器/监督器未加载52候选。只读代码发现restart_app使用 `int(record.get("restarts", {}).get("server", 0))`：缺失预算被当成0，字符串/布尔/负数被接受；latest重读虽然核对run/进程/URL，却未核对预算计数变化。

选择A03统一预算与A11发布前门禁的独立切片：在第52轮隔离控制器候选中，缺失或类型非法的应用重载计数必须视为不可核验，不能在身份探测后或停止应用后才暴露。原server>=3上限和受管重载方式不改变。不是生产元数据恢复、完整STATE schema或授权来源证明。

## 实施方案

1. 仅修改.dev-run/architecture-loop54/candidate/scripts/public_server.py。基线为第52轮已验证候选，先核对目标SHA与实际控制器的相关函数AST；实际scripts/public_server.py、配置、STATE和生产release保持。新增纯函数校验传入state.restarts为dict且明确包含server，要求type(server) is int且>=0，不接受bool、字符串、float、null，不猜0。
2. restart_app读取STATE后先取得可核验计数；未知抛原固定PublicStateUnavailable（PUBLIC_STATE_UNAVAILABLE），不泄原始JSON、路径或底层异常。保留原身份/状态/停止意图/3次上限及正常有效计数的行为。
3. stop_owned_app前的latest重读再次校验计数，并要求与本次起始计数相同；任何计数变化即原“state changed”拒绝，不把旧预算用于当前快照。身份/端口/同名隧道/URL及底层句柄守卫继续保持。
4. 不重构run预算发布时序、不修改计数、不重置周期/stop-start、不新增自动重试、模型或地图请求。停止后结果/计数的完整追踪和全schema/可信来源仍待，此处只保证控制动作前两次观察一致。

## 测试与验收

先保存两个真实修前红：缺计数、bool计数在原候选中仍到达身份探测；修后必须在所有活性/网络/控制/写函数拒绝哨兵之前返回固定未知错误。仅临时合成路径/身份/JSON，禁真实进程/网络。

- 正常：计数0/1/2仍沿原路径只停止原应用一次，不停监督器/隧道；3及更大值保原耗尽语义；tunnel计数变化不冒server预算变化。
- 边界：缺restarts/缺server/空字典、null、列表、bool、字符串、float、负数、NaN/Infinity及异常结构拒绝。无真实维护授权来源就不据语法有效声称可上线。
- 竞争：latest计数增大/减小/缺失/坏类型时拒绝停止，latest计数相同但run/identity/URL变化仍原守卫拒绝。
- 异常/隐私：CLI只打印固定错误且退出1，无原文泄露；坏输入不改STATE/STOP/release/env/data/tunnel配置，不探测/终止/创建进程。
- 回归：第52轮36项与5个原控制器模块80项保持原断言，候选执行路径和字节SHA在测试前后绑定。新函数和restart_app以外AST保持；必要范围证明和JUnit/边界报告归档。

## 工作区、发布与回退

开始前冻结实际release/5保护指纹、root既有源码测试与第52轮候选/旧测试；修改后校对。已有同会话工作已完成，无重叠执行。普通文件变更前已写本文；本轮不读生产消息、探测监听族或重试此前审批拒绝的可选进程族检查。

本地回退是放弃54隔离候选，保留52候选和root全部产品代码；新增测试可单独撤回。未授权的模型/参数/阈值/排序不启用。实际STATE恢复/当前归属/加载预算与具体受管维护仍为独立依赖，不用历史PID/计数造状态、不扩大D2。完工写operations、memory和A03/A11台账，automation继续ACTIVE，11项未完成。
