# 第十四轮：不可恢复的预算停止与旅行HTTP尝试边界

2026-11-01，承接loop13。依据A01/A03/A11及共同Run合同；本轮仅实现/隔离候选验证，不发布、迁移生产或消耗重启。release仍为`20261013-002655-93aa2b`；旧4次真实服务额度耗尽，所有请求用受控transport，不改变Jev/检索/模型选择/阈值/排序。

## 只读发现与目标

ItineraryHandler.propose/execute的admit_model/admit_tool在catch-all内；配额耗尽后普通checkpoint仅检查时限，所以可能落入规则骨架或partial地图并保存。RunBudget没有记录首次停止，捕获异常后提高上限/清除Event/时钟回拨可使后续checkpoint重新放行。导航TravelPlanningTool._read_json每次8秒及重试暂停不读父Run，天气两次HTTP也独立；日程_Budget已有父检查和45秒/24次HTTP子预算，但单次5秒HTTP未收紧到父剩余时间，且RuntimeLimit全转为_StopBatch。

## 实施合同

1. RunBudget保留当前120秒、7模型/8工具默认和现有构造API。用私有锁保护check+increment，首次观察到MODEL_CALL_BUDGET/TOOL_CALL_BUDGET/RUN_DEADLINE/CANCELLED后记录固定stop_code；后续检查/模型/工具/HTTP admission持续抛同一类别，不能靠回退、更改计数或清Event恢复。到达配额的最后一次合法调用仍可完成；只有试图超过上限才停止。每轮新budget独立，不新增恢复接口。
2. 新provider_runtime只提供无URL/身份载荷的HTTP尝试上下文、剩余超时和可取消暂停。没有当前Run时保留原有超时/重试行为；存在Run时尝试前后check，同Run计provider_attempts（已接线HTTP admission，不等于真实出站/全部provider请求），原生timeout取原上限与父剩余值较小者。暂停不越过父deadline，取消后不启动下一次尝试。不强杀正在执行的urllib/SDK。
3. 接既有导航地理编码/路径读取重试及天气HTTP；成功返回、普通异常、重试等待与外层错误回退之前复查停止。既有TravelPlanningTool中的预算/scope/journal错误向外传播，不包装成服务不可用；普通提供商错误的固定公开诊断/安全回退保持。保留原重试次数/延迟、计分及分段几何。
4. 日程_Budget保留子配额/间隔/QPS重试及部分产物合同，原生HTTP和等待再受父deadline约束；父Run停止直接向上传播，局部TOOL_TIMEOUT/TOOL_CAPACITY仍映射原partial原因，不能把服务繁忙升级为全Run永久配额耗尽。ItineraryHandler两处catch明确传播停止；可选模型/response fallback即使吞异常，下一共同checkpoint仍不能继续地图/状态/STM提交。
5. 最小RunJournal预算投影增加非负provider_attempts和固定stop_code白名单，无schema变更，不保存URL、密钥、请求正文或异常文本。旧记录/无该字段输入兼容。新预算显式provider_attempt_scope=travel_http_hooks，旧not_all_provider的instrumentation标签保持兼容，不把旧回执包装成已具备新HTTP观测；计数只覆盖领域admission和已接线旅行HTTP，非全部模型provider/重试/费用。

## 验证与基线

先用隔离正常runtime保存修前反例：真实城市日程模型/工具预算零不能继续，Run/命令不应done/partial、不得保存对话/新proposal；直接budget异常被吞后不能恢复。修后增加阶段和HTTP重试/普通异常后取消、迟到响应、父超时收紧、QPS、天气、子预算区别、线程竞争、RunJournal固定投影、无Run兼容及新Run不继承停止。实际增强入口/命令/journal与受控公共HTTP联测；其他账号不受污染。

actual-release候选承接loop13的32源文件，再精确加入provider_runtime及此前未入包的extended.py（先核对release差异，不整包带入）。若为完整合同还需其他文件，先在本设计补录。相关专项通过后运行限定组合及8类foundation gate，保留修前/失败XML、源码/基线指纹、diff与结果；contract_passed不等于release_eligible。

## 限制与回退

本轮不宣称覆盖所有LLM client/异步/流式/Jev/router/后台Wiki/所有工具；统一provider总预算和SDK内部尝试计数仍后续实施，本轮未增加未审的总HTTP配额。直接未绑定Run的旧调用只保留原有局部控制。已提交的确认/事实/计划不回滚，跨库协调仍未完成；晚到HTTP只停止后续工作，不称底层已杀死。下一步继续LLM/re试全预算，再有限observe/revise及完整发布门禁。

撤销仅恢复本单元冻结源文件与新helper接线，不覆盖其他dirty工作、不删除数据/新日志字段；当前未发布，无线上回退。后续限定发布需单独完成受管门禁、SHA、备份/兼容回退，保留greenagent.top/data-prod/8001/命名隧道与网络及既定重启次数限制。
