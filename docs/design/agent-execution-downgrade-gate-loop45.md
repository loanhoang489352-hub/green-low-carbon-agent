# 第45轮：旧执行器回退的持久协议预检

2026-11-05，Asia/Shanghai。已读PROJECT_MEMORY、持续推进合同、11项审查和台账，确认第44轮执行结束且已回退验证，D2未答。本轮选A03/A11独立单元，不重启/维护/部署，不重复询问D2，不使用真实模型地图额度。

## 依据及范围

第34/36/41轮已有Run及接收取消、幂等命令、Run/步骤/公共产物的同库守卫。它们的回退记录明确要求：不能让不读取消意图的旧执行器重新接管旧编号。当前缺一个可实际运行的只读检查；只保留表、不删数据并不足以保护这些协议。第44轮五源报告不引入这些写入，不将本轮检查添加到尚待答的D2范围。

新增`src/server/execution_downgrade.py`及显式CLI `scripts/check_execution_downgrade.py`。只针对不支持本批持久协议的legacy执行器，采用保守规则：11张已知协议表中任一有记录即blocked，包括终态/已确认取消，避免丢失幂等回执或把已确认停止当作可重放。涵盖Run/步骤/提交/观测/公共产物、Run取消、命令、接收回执/命令关联/接收取消及owner登记。空新schema不单凭“有表”判数据不兼容。

这是固定协议安全合同，不是模型/检索阈值或排序选择。不改变现有Run、claim、取消、画像、task_envelopes、Wiki、地图/候选或历史行为，不新增数据库迁移，也不修改正在使用的受管控制器。

## 只读与未知状态合同

必须传入明确数据库路径，不从.env、DATA_DIR或默认生产路径推断。以mode=ro、query_only及单一BEGIN读取sqlite_schema结构和固定表的`SELECT 1 ... LIMIT 1`；不取owner、原请求、位置、正文、payload或异常消息，不COUNT大表。路径不存在/打不开/损坏/忙/已有表缺必需列/表被view或virtual替代/未知agent_协议对象时返回unknown，不能默认为空或兼容。仅已知普通表使用固定白名单SQL标识符；不执行数据库中存储的SQL。

输出是固定schema版本、固定目标legacy、状态/原因和11个present/empty/absent/unknown结果；不给私密路径、表外名称、用户ID或异常原文。blocked优先于unknown（已观察到明确阻断仍保留）；无阻断但有未知则unknown；都明确无记录才no_recorded_protocol_data。SQLite WAL以正常只读模式读取已提交WAL，不能用immutable忽略WAL；SQLite自身可能需要WAL共享内存文件，不承诺所有sidecar字节恒定。不会创建缺失DB、迁移表或写业务数据。

所有结果均标明point_in_time、writers_quiesced=false、legacy_start_authorized=false、scope不含完整state/画像/跨库兼容。单次快照不能防其后写入：未来调用方必须先按受管机制确认所有写入者真正退出，再重新检查，且还需限定目标SHA、全部依赖兼容、备份/回退及正常审批。CLI返回0仅表示此快照没有已记录的协议数据，blocked/unknown返回2；不提供force、忽略意图、自动清表/杀进程/重放或自动发布选项。

## 验证

先留缺实现的两个真实失败反例，再实现。使用合成SQLite/账号，验证缺库不创建、legacy普通数据不读、空新schema、11表各自阻断、终态幂等/已ack取消仍阻断、坏schema/未知对象/损坏/锁定固定失败、WAL可见与单一snapshot竞争边界、输出隐私及只读SQL。用真实现有RunJournal/CommandLedger/JobReceiptStore/取消函数建立合成记录并从独立CLI进程读取；不伪造自然人数据，不把合成测试当真实服务或发布验收。

从当前实际release建立本批两源隔离候选，不带data/reports/logs/DB/.env。新CLI在候选进程中只导入新增helper及标准库；root验证真实写入者，候选只需读取同一合成DB，由此验证两源依赖闭包。按影响面运行新合同和原取消/claim相关模块，不为新增未接线只读工具重复全体2348测试。冻结前后71已有产品源、原相关测试、release目标/manifest及配置SHA；保留失败、源、SQL/CLI边界和结果。

## 回退与状态

本轮仅新增两源和测试/操作证据；撤销时移除新增工具入口即可，不碰任何表、旧运行、幂等/取消意图或其他dirty。不会将blocked变成发布失败原因的生产根因，也不追认第44轮为成功。发布控制器的强制接线、明确目标的前向兼容层、真正停写后的事务/文件边界及取消aware部署回退仍待。结束更新operations、PROJECT_MEMORY和A03/A11台账，严格标本地验证/未部署，11项与automation继续ACTIVE。

## 首轮验证后的身份匹配补强

首36新/158相关通过后，代码复核发现SQLite标识符不区分ASCII大小写，而初实现sqlite_schema的前缀/字典匹配区分大小写，可能把AGENT_RUN_CANCELLATIONS当缺表。先保留通过结果及初版两源/测试，再增加大写已存取消、大写未知未来协议和大写坏schema三个反例。读取sqlite_schema时使用SQLite自身lower(name)/lower(prefix)规范化，查询仍固定白名单；不能因大小写忽略取消或未知对象。此为数据库身份匹配修正，不改变零协议记录的保守合同；原表/数据不重命名，不回填或删除。
