# 第48轮：出口检查保留已观察的控制异常

2026-11-06，Asia/Shanghai。按[设计](../design/agent-control-exception-boundary-loop48.md)续接第47轮。**两源已实现并完成本地相关验证，未部署；生产源码/数据/进程未改动。11项及automation仍ACTIVE。**

## 实际缺口与改动

原provider/LLM contextmanager、同步decorator和工具等待的finally无条件checkpoint，可能在已收到原生取消/JobCancelled/KeyboardInterrupt/SystemExit后，再用新的取消或过期异常覆盖原对象。异步decorator原先只单列CancelledError，其他三种仍会被覆盖。第46轮的命令/传输分类修复没有解决这一层。

只改`src/agent/provider_runtime.py`、`src/agent/tool_runtime.py`。两个contextmanager和同步decorator改为显式try/except/else，四种实际控制异常bare raise；异步decorator扩原控制异常except。工具runtime只在等待区域设置propagating_control标记，传播已观察控制异常时不再执行重复的finally checkpoint。没有按类名推断或转换异常。

正常结果仍须出口checkpoint，普通错误/同名伪CancelledError仍服从原取消/预算检查。工具native TimeoutError→TOOL_TIMEOUT旧合同、逻辑调用计数、真实future退出才释放资源、LLM重试/认证/超时、Run状态归类和幂等/提交守卫不改；没有新参数、排序/阈值、schema或持久化动作。尚未观察到工作线程异常之前的父级轮询检查顺序保持，不宣称原控制异常有跨线程全局优先级，也不声称SDK被强杀。

## 修前反例与最终验证

命令：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop48/run_tests.py <模式>`。独立DATA_DIR/空ENV_FILE，合成账户、密钥、响应，mock与离线配置；正常审批下的本机权限用于Windows asyncio回环和既有HTTP合同，审计继续禁止非回环连接。

| 模式 | 实际结果 |
|---|---|
| root-baseline | 2个真实修前失败，2.50秒；provider内原生取消被event检查替成JobCancelled，sync内KeyboardInterrupt被过期检查替成RUN_DEADLINE |
| root-focused | 420通过、5旧utcnow警告，68.49秒，无失败/跳过 |
| candidate-focused | 同一420项通过、5旧警告，71.96秒，无失败/跳过 |

97项新合同包括四异常×五边界×event/deadline、迟到值/普通错误/同名伪异常的负向矩阵、24种真实RunJournal/CommandLedger组合，以及实际asyncio Task的取消对象跨transport/decorator保留。工具矩阵使用真实ThreadPoolExecutor/Future，在Future.result已经给出真实结局后才注入虚拟停止，未完成poll timeout不触发停止；关闭自有pool后资源计数为0，不靠睡眠猜测竞态。真实合成journal/command状态对齐、异常原对象及旧编号不重放均通过，无原异常私密文本进入持久记录。

323项旧相关合同来自11模块：budget_stop_loop14、travel_http_budget_loop14、async_wait_loop19、tool_resources_loop37、durable_wait_cancellation_loop36、native_command_cancellation_loop46、transport_cancellation_loop46、tool_runtime_logic_20261023、llm_transport_loop15、model_admission_loop16、llm_wait_loop17。原模块均与第47轮候选副本SHA一致，未修改原断言；含三入口取消/身份清理、持久取消/迟到拒发、活跃资源/终态快照、原生timeout、SDK认证/重试、配额耗尽不可被fallback清除及家庭/日程集成。

root和候选各记录45次本机连接，非回环尝试0，真实模型/地图请求0。两次420是同一受影响合同在两份源范围复核，不是840个独立样本、推荐收益或全架构任务质量验收。

## 实际release基线与本地候选

以第47轮已上线release `20261013-002655-93aa2b` / 当前manifest为基线，排除data/reports/logs/DB/.env，覆盖既有73个架构受跟踪源生成本地累计测试候选；本轮只改其中两源，其他71源SHA保持。第25轮公共codec仅复制其冻结测试夹具。两个新增改动的[差异](evidence/architecture-loop48/candidate-changes.diff)、[源清单](evidence/architecture-loop48/candidate-sources.json)、[结果](evidence/architecture-loop48/cycle48-result.json)已留存。

完整持久执行器测试候选使用root原main；从实际legacy main去掉第47轮仅适用于旧执行器的两个拒启动块后，AST与该main相同，差异显式核验。这不是取消生产门禁：实际main和helper原SHA未变，本地候选不部署、不自动认定新启动协议或依赖闭包合格，release_eligible=false。不可把这次局部420通过解释为73源均已完整验收或两源可直接上生产。

对第47轮666个非目标opaque指纹、其两个目标和manifest、第46轮取消两源及5保护文件复核保持。只读状态文件中的run/监督器/应用44132/隧道/计数2/0保持；没有另做进程活性或监听族复核，不将状态文件观察冒充新的存活证明。原greenagent.top/data-prod/8001/命名网络保持，没有服务请求、数据迁移或生产控制。

## 证据与下一步

21个证据文件逐项SHA核验，见[清单](evidence/architecture-loop48/evidence-manifest.json)。包括真实红/最终XML与日志、源/前源、两个改动差异、边界审计、源绑定及公开Python/SQLite版本；无DB、.env、raw生产manifest、生产日志、原始对话/定位或私有产物。

本地回退仅恢复`.dev-run/architecture-loop48/before`的两源，须核本轮当前SHA，保护其他dirty和所有持久记录。实际Run状态/预算阈值没有迁移，不需数据库回退。

当前server计数2/3，仅余一次加载不能同时预留发布与回退；本轮没有发布/重启/新维护或索取D2重复同意。完整受管停写、目标协议与依赖闭包、独立任务质量、队列/恢复/保留/跨库、Jev/检索先审、新真实载荷/预算、地图安全控制台和自然人测量依赖仍待。继续其他独立工作，不因本轮通过或缺少外部材料把11项改成完成。
