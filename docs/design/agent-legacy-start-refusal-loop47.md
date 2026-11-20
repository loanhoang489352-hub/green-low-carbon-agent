# 第47轮：旧执行器启动必须拒绝不兼容持久协议

2026-11-06，Asia/Shanghai。已读PROJECT_MEMORY、持续推进合同、架构审查与台账；第46轮结束，无重叠工作。以第46轮两源上线后的实际release为基线，A03/A11继续第45轮预检的真实启动接线。模型/排序/阈值不变，无新真实模型或地图预算。

## 依据与限定范围

实际release的GreenAgent尚无root累计Run/command体系。第45轮`legacy_execution_probe`已能以只读快照辨认11类协议记录，但没有调用者阻止旧main启动。若未来写入Run、幂等回执或取消意图后恢复该旧执行器，仅保留表而不读它们，会绕过新语义。这是独立可验收的拒绝边界，不需要现在整包部署Run体系。

在已有`src/server/execution_downgrade.py`添加固定异常及`reject_incompatible_legacy_start(database)`。复用原探测，不改SQL/报告/CLI：只有`no_recorded_protocol_data`不触发本维度拒绝；`blocked`抛固定LEGACY_EXECUTION_PROTOCOL_BLOCKED，unknown抛固定LEGACY_EXECUTION_PROTOCOL_UNKNOWN，不回显数据库路径、表外名称、用户值或错误原文。原报告的writers_quiesced和legacy_start_authorized仍false；不因通过这一检查声称整体发布授权、停写或前向兼容。

从**实际第46轮release**生成最小候选，将固定调用块接入`main.run_server`和`main.run_cli`的第一条可执行语句，先于日志目录创建、init_app/schema/调度、agent初始化或HTTP绑定。路径由已有paths.DATA_DIR解析后显式传`dialogue_state.db`；检查只读、不创建缺库。未知/缺失数据库拒绝启动，不能自动造空库绕过。正常初次部署需另有明确空库准备，不能假装所有新安装兼容。

这是针对已审阅旧执行器的两源兼容候选：新增helper、旧main两处固定插入，去掉插入后AST必须与实际main相同；不将root未来Run能力误标旧版。root main保持原样，root helper有共用实现及测试；不复制root累计源/命令路由/其他dirty，不修改受管控制器。今后完整Run候选不能照抄此legacy main，应按其自身协议及兼容门禁审阅。

## 验收与隔离

先保存缺拒绝入口/缺main接线的真实红测试，再实现。合成SQLite覆盖11表各自一条记录、终态命令、已确认取消、空已知schema、旧普通状态、缺失/损坏/锁定/未知和非普通表；异常内容固定，原只读报告合同不变。采用真实Run/command/receipt写入者准备合成数据验证，不读取或外发生产原始用户数据。

在最小actual-release候选中执行两份真实main函数体：拒绝须发生在任何init_app/日志/agent/HTTP动作前；允许仅表示原后续流程可到达，合成stub在第一后续动作终止，不调用provider。新函数源码/候选文件路径及限定AST都核验。另用正常隔离ENV_FILE/DATA_DIR的独立进程运行候选main Web和CLI，blocked/unknown应固定失败，网络审计证明没有对外连接，合成DB/目录字节保持。受管发布不通过生产chat制造取消。

按影响面运行新测试、第45轮原39个合同及原能力启动/主入口相关测试，冻结73已有产品源除helper外、既有测试、候选目标/非目标与配置SHA。保留失败和skip，不能将pytest数当任务成功率。所有测试库和账户隔离，真实模型/地图请求0。

候选隔离补充：首root90项通过，而将同一全组直接放入旧候选时51项因测试准备器导入不存在的Run模块失败，保留原日志/XML。不能把root Run模块补入两源产品候选来满足夹具。测试schema由root真实模块常量导出为纯测试SQL并绑定SHA；候选仅执行新启动边界的45项，六个真实writer合同及原39个合同仍在root执行，root测试同时调用候选只读CLI。候选不包含这些writer，明确取消选择六项而非伪装为候选已测或跳过。原39测试源码不改。

## 发布、风险与回退

仅在实际生产库的**只读固定状态投影**明确no_recorded_protocol_data、源码基线/测试/非目标SHA/备份全部匹配时考虑限定上线；blocked/unknown只记录原因，不删表、不清意图或自动换数据目录。先备份旧main/manifest，记录helper原不存在；新增helper只允许在核对其SHA后移除。主入口D2原观察接线全部保留，第46轮取消两源/连接HTML/D1保持。

沿已授权限定发布，原同run受管app加载最多1次、预留最多1次精确回退；不新stop/start维护、prepare整包或改计数。发布前后本机/公网首页/health/ready/能力报告各8项，默认TLS和原网络。若再次出现ready先于监督器running刷新，保留原记录，仅有界只读等待/恢复核验，不追加重载掩盖时序。保持greenagent.top、data-prod、8001、同名隧道与网络。余量或审批不满足时留下本地候选，不扩维护授权。

本次回退不引入新协议数据，恢复两旧目标/manifest的允许范围取决于实际拒绝检查：若发现已新增协议记录，不能恢复一个会忽略它们的旧main。先保持拒启动或保留修复后的main，明确记录未恢复并等待具体兼容处理；不能为恢复网站而删除用户数据。普通验证失败且固定探测仍明确无协议记录时，才可按备份精确回退一次。此门禁只防启动时已存在的不兼容记录，单次快照不能保证其后无其他写入者；完整受管停写/目标协议绑定及运行期多写入者协调仍待，不称quiescence完成。

结束归档两源/限定AST/测试/状态/部署或未部署原因，写operations及PROJECT_MEMORY/A03/A11。11项与automation ACTIVE；保留先审、真实载荷/预算、地图安全上下文与自然人测量依赖。
