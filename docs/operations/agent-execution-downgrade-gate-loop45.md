# 第45轮：旧执行器回退协议预检已本地验证，未部署

2026-11-05，Asia/Shanghai。承接[设计](../design/agent-execution-downgrade-gate-loop45.md)及第44轮；本轮执行已结束，D2未答，11项/automation ACTIVE。

## 实现及实际边界

新增server/execution_downgrade.py与scripts/check_execution_downgrade.py。针对不支持持久协议的legacy执行器，11张Run/步骤/提交/观测/产物、取消、命令、接收及owner表任一有记录即blocked，终态命令和已ack取消也保留阻断。空有效schema/旧库无协议记录才no_recorded_protocol_data；缺库、不可读/损坏/锁定、坏列/非普通表和未知agent_对象unknown。SQLite自身lower匹配名称，防ASCII大小写漏表；只用固定表的SELECT 1 LIMIT 1和schema元数据，不取用户字段或异常正文。

显式路径、mode=ro/query_only、单一BEGIN，正常读取已提交WAL，不用immutable。输出固定字段/原因和存在性，不含输入路径、owner、正文或未知表名；所有结果point_in_time=true、writers_quiesced=false、legacy_start_authorized=false。CLI退出0仅此快照无已记录协议数据，blocked/unknown退出2。没有force/清表/重放/进程控制/发布入口；普通SQLite WAL共享内存行为不冒称完全无sidecar。

这是可运行的本地预检与CLI，不是已经接入受管部署的自动门禁。停写后的重新核对、目标源码/能力绑定、完整任务/画像/跨库兼容、强制发布/回退接线仍待；不能用绿色检查报告授权启动旧代码。未扩D2五源范围或重试第44轮。

## 验证和可复核依据

均使用仓库`.venv/Scripts/python.exe -X utf8`：

- `-m pytest tests/test_execution_downgrade_loop45.py -q --junitxml=.dev-run/architecture-loop45/baseline-tests.xml`：缺实现时两个真实失败，2.68秒；实现后相同两项通过0.39秒。原XML/日志保留。
- `.dev-run/architecture-loop45/run_tests.py --new-only`：初36项通过7.33秒；包含11张真实writer schema分别阻断、终态/取消、只读/隐私、坏schema/虚拟表/未知协议、缺库/损坏/锁定、WAL和并发快照，以及独立CLI。
- `.dev-run/architecture-loop45/run_tests.py`：首次5模块158通过、1旧DeprecationWarning，65.79秒。冻结初版两源/测试/通过证据后，SQLite大小写复核新增3个反例，`-k uppercase`均真实失败（0.77秒，36项未选）。仅修一个schema查询常量，最终同5模块161通过、1旧警告，47.58秒，其中39新、122原合同；无失败/跳过。原四模块SHA及最初36测试体保持，不改旧断言。

真实RunJournal/CommandLedger/JobReceiptStore/取消函数生成合成记录，含Run取消ack+终态done命令、接收取消ack；CLI独立进程读取同一库并返回blocked。自定义合成owner epoch沿原协议为unknown，不在本轮宣称OS退出证明。候选CLI分别验证missing→2、empty→0、populated→2。子进程审计拒绝网络/其他数据库；父测试审计非本机尝试0，本机合成HTTP连接6。模型/地图真实请求0，所有数据库/账号隔离，生产库未打开。

并发测试使用WAL及Event屏障：读事务建立快照后另连接提交取消，本次仍是无记录快照，下一次blocked；因此明确证明单次报告不能当持续许可。SQL authorizer拒绝用户表读取与DML；只检查固定schema/存在性。此证据不等于生产并发性能、用户效果或完整恢复验收。

## 限定候选与生产保护

最小候选精确两新增源+实际release原server/__init__.py一依赖。原initializer含typing和未调用register_router，并非空文件；准备脚本的首次空文件断言在复制前失败，保原脚本及工具输出摘要（非伪造原日志），修为限定AST/SHA检查后成功。未复制完整src/web/KB，更未带data/reports/logs/DB/.env。候选CLI只运行这三个源码与标准库；真实writer在root合成库建记录，避免把大量未发布执行器偷偷混入最小候选。

两新源SHA见candidate-sources.json；已有71产品源、4原相关模块、受保护5配置/控制器、实际release相关源及manifest均保持。沿第44轮已核验的662非目标路径散列/内容SHA再次全部匹配；只归档散列，不归档生产原始manifest或用户路径。未重跑累计73源全量测试，也不声称它们已通过本轮独立质量门禁；本批仅两源只读工具，未接运行链。

**发布状态：未部署，未迁移生产数据库，未维护、重启或控制任何进程。**第44轮恢复后的D1与连接修复基线保持；本轮没有新的公网探测或把旧HTTP检查当当前活性证据。D2具体维护仍待原问题的明确答复，不重复催问、不改计数或以本工具绕过审批。

## 下一步与回退

后续将本预检与具体限定发布目标、全部写入者真实退出证明、目标能力/源码SHA及备份回退串起来；未知或blocked只停止不兼容旧执行器接管，不清理回执/取消记录或自动重放。其他独立架构工作可继续，独立质量/真实provider新预算、先审/安全地图上下文和实测仍待。撤销本轮新增工具不触碰任何业务表或其他dirty；新CLI未接线，移除只影响手动预检。

本轮证据目录evidence/architecture-loop45含源码、首次失败/通过、case反例、最小候选依赖、测试边界和逐文件SHA。2个初始失败对应模块缺失，不冒称已在线的取消丢失事故；3个case失败是本地新工具的真实漏判，已修。A03/A11及全部11项均未完成。
