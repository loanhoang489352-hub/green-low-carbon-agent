# 第55轮：长历史的命令恢复读取门禁

日期：2026-11-10，Asia/Shanghai。对应[先行设计](../design/agent-command-archive-read-loop55.md)。状态：已设计、已本地实现、已本地验证；未部署，release_eligible=false。

## 实际改动

仅产品源`src/agent/commands.py`：冷恢复读取沿现有历史/STM的16MiB容量，在SQL取值前检查TEXT类型及UTF-8字节长度；不截断或删除历史。归档必须为对象消息数组，assistant metadata非空时必须是对象；唯一marker、回执SHA、正文一致性、终态、公开过滤与原pending语义保持。payload验证先检查对象，过深JSON/结果使用固定不可用错误，不自动重放业务。

新增`tests/test_command_archive_read_loop55.py`，最终45个正常/边界/异常合同。另只调整旧第8轮单一evicted参数的预期，验证完整归档不随热50条淘汰且重复请求不执行新模型/工具；其他损坏/删除仍CommandConflict。

## 验证过程与当前结果

- `python -X utf8 .dev-run/architecture-loop55/prepare.py`：冻结commands修前字节、其余570个源码/测试/控制器与674个实际release/配置文件SHA；没有生产进程或数据库探测。
- `python -X utf8 .dev-run/architecture-loop55/run_tests.py before`：三项真实修前红，分别为非法消息、非法metadata抛AttributeError及超限归档进入JSON解码。最终45测试文件下复核仍三红，42取消选择，不将修前红算通过。
- 首批新测试43全过；增加冷进程与真实路由函数验收后为45项，纳入最终相关集合。
- 初次`related`：272过/24失败。一个旧evicted预期与11月7日完整归档冲突；另23个接收回执用例由harness动态使用被测试夹具改变的tempdir导致误拒，部分未接收引起后续None。原XML、边界与driver保留为initial-related，不作验收。
- `existing-before`：原旧evicted用例配本轮修前commands也同样失败（DID NOT RAISE），确认不是这次读取门禁新引入。补设计后只修该分支，保留不重复执行、其他损坏拒绝，并增加热50/归档54断言。
- harness固定安装时原临时根，允许域仍仅本轮目录与原系统临时目录，不加入生产；重跑完整296相关用例全部通过。

最终命令`python -X utf8 .dev-run/architecture-loop55/run_tests.py related`：296通过、0失败/错误/跳过，238.92秒；包含45项新测试及251项旧合同，其中250项原断言保持，1项evicted按先行设计更新。两条旧datetime.utcnow弃用警告保留。最终新测试/目标源SHA在子进程前后核对；全部八个旧模块参与，其中七个原字节保持，另一个仅允许单一测试函数改变且其余逆AST一致。

正常验收包括done/partial/waiting_user及待封回执、100/1000轮后第一轮命令结果恢复、冷进程不导入core/main、返回副本/公开过滤。边界包括16MiB恰好通过、+1和多字节UTF-8按字节拒绝、SQL解码前限制取值、唯一marker及未知/外人同形。异常包括坏JSON/深JSON、非对象消息/metadata/结果、BLOB/损坏库及原有损坏SHA/正文拒绝；新路由函数测试实际映射固定503且不获取agent。

`python -X utf8 .dev-run/architecture-loop55/finalize.py`完成：commands仅常量和两函数变化，其余源逆AST保持；除该旧测试外569个既有源码/测试/实际控制器原字节、674个release/保护文件SHA保持。commands从`d72b265151629c3ab1b061071df8bd928d9fecd6e051d49f52e2425e680c7109`变为`d2cce542bf47ab45a147dbdd77008db34bd0dd7533a6e3b08fc28cc73570c0c8`。22个证据文件逐一SHA核验。

最终各测试阶段无网络或越界数据库尝试，stdlib平台元数据预热各2次单独计数；合成冷读/竞争子进程按白名单记录，没有生产进程探测/控制。首轮harness拒绝发生在SQLite连接打开前，均为被误拒的测试临时库，不是生产访问。

证据：[总结果](evidence/architecture-loop55/cycle55-result.json)、[差异](evidence/architecture-loop55/commands-changes.diff)、[最终XML](evidence/architecture-loop55/related-tests.xml)、[边界](evidence/architecture-loop55/related-boundary.json)、[SHA索引](evidence/architecture-loop55/sha256.json)。首轮失败XML/边界/driver、旧测试修前字节和修前单例失败均封存。

## 范围与下一步

本轮没有真实模型/地图请求、生产数据库读写、DDL迁移、维护、重启、进程控制或受管STATE恢复。没有重试先前受限的监听进程族核验；不使用历史PID/计数、不扩张D1/D2维护授权。

本地回归证明归档及回执读取合同，未评估真实模型答案准确率或自然人收益。合法归档仍整段解码扫描，16MiB不是无限保留；活跃STM结果读取、跨库Run/job保留删除与完整依赖发布门禁仍待。只读实际release依赖核查：commands/run_journal/run_context/run_cancellation/job_admissions/conversation_archive六模块均未发布，单文件不能独立发布；这不是已部署功能。

本地回退仅还原本轮commands差异及旧测试该分支，使用本轮修前字节/逆AST核对，不覆盖其他dirty。后续继续可信受管恢复/限定候选、Run跨库闭包、独立任务质量和既有检索/Jev先审、新真实服务预算及地图授权依赖。11项未全部完成，automation ACTIVE。
