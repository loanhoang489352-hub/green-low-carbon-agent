# 持久化显式Run取消：loop34 实现与本地验证

2026-11-03，Asia/Shanghai。**本轮有限范围已设计、已实现、本地候选已验证；本轮没有独立审查，未部署，11项未完成。** [设计](../design/agent-durable-run-cancellation-loop34.md)、[结果](evidence/architecture-loop34/cycle34-result.json)、[证据SHA](evidence/architecture-loop34/evidence-sha256.json)。

## 实际行为

新增agent.run_cancellation及冷server适配器，exact鉴权POST `/api/agent/run/cancel`只接conversation_id/run_id。登录身份先于严格body/scope和固定任务库路径。mode=rw不创建数据库/旧schema，不加载agent/账户/模型/记忆；单BEGIN IMMEDIATE核canonical Run owner/cid，unknown/foreign统一404，running时写一条幂等意图。终态不新增/重开，返回not_running；已请求且实际Run终态cancelled才返回acknowledged。接口明确underlying_calls_stopped=None、committed_artifacts_rolled_back=false。

正常RunJournal初始化幂等创建agent_run_cancellations（run_id唯一、owner/cid/请求时间），没有自由原因、对话/位置/密钥。checkpoint复用原budget/event/JobCancelled；step/观测/state receipt/final snapshot沿同conn写入守卫核意图，done/partial终结在同写事务复核。取消先提交时迟到成功不能终结；成功先提交时新取消只返回not_running。原cancelled/failed终态保单赢家，失败不改称取消ack，退出证明/状态CAS/原命令回执保持。

这提供合作式持久化意图及提交边界，不强杀SDK/线程。阻塞等待直到下一个已有checkpoint才感知，没有为所有SDK等待循环新增持久化轮询；现有job按钮未接新API。已提交state/观测/其他库或已发出内容不回滚，不称跨库原子交付、通用重启恢复或全部引擎等价。

## 验证与失败

- 修前两个缺端口反例分别为agent/server取消模块不存在，保原XML；实现初2项通过。
- 首32项31通过1失败：bool run_id底层会拒绝，但server适配器先求值state_path。没有打开数据库；原守卫要求无效输入先校验。保原6来源与失败，先补设计，再复用纯scope校验于路径求值前，未放宽断言。
- 最终**36项专项通过（4.56秒）**：跨连接/真实子进程持久化、owner/cid/终态/幂等、冷库/旧schema不创建、strict body/认证顺序、失败与坏意图、真实事务竞争、step/迟到state回滚、末次checkpoint至finish间取消、受控模型迟到及公共地点返回后无新观测/final/命令成功。测试中的lease注册只在本模块隔离fixture中stub，不拿新用例证明owner退出协议；原退出/claim套件纳累计保兼容。
- `.venv/Scripts/python.exe .dev-run/architecture-loop34/run_candidate.py`：实际release限定**65源（36新增含原2evaluation）/74模块，2057项=2053通过4跳过，99次既有utcnow弃用警告**。控制台333.43秒，XML测试计时330.290秒，不从计时差异推导性能变化。**295项相关**从最终XML提取，不另行重跑/重复累加；loop新专项累计1227。
- 原8类39项foundation合同通过，11模型/10工具admission、65次受控传输（仅该门禁的计数范围），contract_passed=true、**release_eligible=false**。不是独立质量、真实provider/SDK、开启检索或可选引擎验收。本轮未调用真实模型/地图服务，旧4次额度未复用。
- 三冻结来源与loop33一致、其余60累计源SHA保持；context限定checkpoint外AST、journal原schema字符串及限定方法外AST、router原路由及新handler外AST保持。65目标workspace/candidate/原release、harness/spec/tests及旧codec测试fixture绑定核对；dirty政策不混入，因子/KB以release为基线。没有产品变化理由，不重复已过整套。

新API检查直接调用真实注册handler，使用隔离current_user与JSON响应；**未对新路由运行真实HTTP _dispatch/login/session，也未做新前端/浏览器验收或独立审查**。全套包含原HTTP回归，但不能将其冒作新路由完整会话验收。

命令/证据：[修前](evidence/architecture-loop34/baseline-tests.xml)、[首32项](evidence/architecture-loop34/focused-tests.xml)、[最终专项](evidence/architecture-loop34/final-focused-tests.xml)、[累计XML](evidence/architecture-loop34/candidate-tests.xml)、[相关XML](evidence/architecture-loop34/related-from-candidate.xml)、[门禁](evidence/architecture-loop34/task-gate-report.json)、[候选](evidence/architecture-loop34/candidate-sources.json)、[兼容核对](evidence/architecture-loop34/compatibility-check.json)。隔离SQLite/账号、固定响应；网络拒绝守卫保护新专项，完整候选的本机受控HTTP/子进程按正常审批执行。

## 地图中断、部署与后续

已补录用户“完成动态地图修复上线”的[设计](../design/map-dynamic-restoration-2026-11-03.md)及[上轮浏览器安全中断](map-dynamic-restoration-interruption-2026-11-03.md)。仍等待已请求的安全登录控制台标签，本轮没有重试或换UI通道绕过、没有新的SDK真实验收。地图仍未修复上线，不把本轮取消API验证当地图完成。

生产迁移/发布/重启/配置/网络均未操作，greenagent.top/data-prod/8001/命名隧道和原release保留。实际新表仅隔离候选创建。回退只撤本轮3改2新与路由，保新表/意图/已存数据，不整包覆盖dirty；未来上线仍需完整门禁、限定SHA/备份/回退和受管加载。

A03还待前端可用控制/更完整等待感知、通用恢复、保留删除及交付/跨库；A11新接口HTTP/独立任务质量/真实服务/可选引擎和旧异常延迟仍待。其余完整产物/画像事实版本/旅行可行性/端用途联合模型、检索/Jev先审、自然人基线复测不变。后续先补本接口实际鉴权HTTP/合适审阅与客户端衔接或另一有依据的门禁缺口；用户提供安全控制台上下文后优先接续动态地图。11项未完成，automation ACTIVE。
