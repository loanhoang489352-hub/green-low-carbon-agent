# 第47轮：旧执行器启动拒绝门禁已限定上线

2026-11-06，Asia/Shanghai。依据[设计](../design/agent-legacy-start-refusal-loop47.md)，续接第46轮实际release，无重叠执行。**已设计、实现、验证并限定部署本轮legacy启动拒绝切片；完整Run体系和11项架构验收尚未完成。**

## 实际实现

第45轮预检原来没有启动调用者。现在已有helper增加`LegacyExecutionStartBlocked`与`reject_incompatible_legacy_start`，按原只读探测结果拒绝：任意已知协议记录→LEGACY_EXECUTION_PROTOCOL_BLOCKED；未知/缺库/损坏/不完整schema→LEGACY_EXECUTION_PROTOCOL_UNKNOWN。异常仅固定代码，不含路径、表外名称、原始异常或用户值。旧probe的SQL/报告/CLI合同不改，writers_quiesced、legacy_start_authorized仍false。

从第46轮实际release只生成两个目标：其main在run_server和run_cli的docstring后立即检查显式DATA_DIR/dialogue_state.db，先于目录/日志、init_app/schema/调度、模型与监听；新增只读helper。删除两处插入块后AST等于旧main，root helper去掉末尾新增类/函数后AST等于第45轮。root main不改，以免把root未来持久执行器误归legacy；72个其他已跟踪产品源保持，不混发累计Run/commands/新路由。

空已知schema或普通旧状态不触发本维度拒绝；这不是总体启动/发布许可。缺库拒绝且不自动造空库。此限制针对已审阅旧执行器，不检测任意代码的协议支持，也不保证之后没有其他写入者。完整受管停写、运行期协调和新执行器目标协议绑定继续待办。

## 隔离验证与失败

命令：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop47/run_tests.py <模式>`。空ENV_FILE、独立DATA_DIR/合成账户与密钥、mock模型/离线库。非回环外连审计阻断；四个独立真实main进程额外禁止socket.connect/getaddrinfo/bind，验证Web/CLI在blocked/缺库时拒绝，agent.core未加载、网络尝试0、DB字节/目录不新增。

| 范围 | 结果 |
|---|---|
| 修前candidate-baseline | 3项真实失败：缺拒绝函数，Web/CLI均先到达启动副作用；3.86秒 |
| 首root专项 | 90通过，19.64秒 |
| 首错误候选全专项 | 51失败、39通过，11.10秒；测试准备器错误导入候选不存在的Run模块 |
| 最终root-focused | 90通过，21.84秒；含51新合同及第45轮原39合同 |
| 最终candidate-focused | 45通过、6明确取消选择，11.51秒 |
| candidate-final，原27模块+新入口模块 | 595通过、4旧跳过、6取消选择、10旧utcnow警告，228.35秒 |
| 发布/回退演练 | 首9通过5失败（fixture漏建实际release已有server目录）；补合成非目标文件后最终14通过，14.29秒 |

候选不能为夹具补进未发布Run模块。改为将root实际schema常量导出纯测试SQL并冻结SHA；候选45项直接读取这些表，六个真实Run/command/receipt writer合同和原39项在root运行。原39源码不改；root原39还通过候选独立CLI读取合成DB。六项取消选择不计候选已验证或skip。各组重叠，不能将通过数相加当独立样本/任务成功率。

51新合同覆盖两入口、11种真实schema各有记录、普通旧库/空协议schema、缺失/损坏/未知/view/坏列/大写未来表、真实writer终态命令与已ack两类取消及四个新进程。根/候选外连0；最终候选旧AMap冒烟8次DNS在连接前阻断并跳过，本机HTTP18次，真实模型/地图0。最初失败日志/XML、初版夹具、最终结果均保留，没有把缺依赖解释成产品失败或添加运行时依赖掩盖。

## 实际发布与回退保护

实际基线仍`.public-run/releases/20261013-002655-93aa2b`，但使用第46轮新manifest。发布前只读固定投影为no_recorded_protocol_data；不读取普通dialogue_state行、不外发生产资料。备份旧main/manifest，helper原不存在；冻结666个非目标opaque SHA、5个保护文件、D2四个非main能力源及第46轮两取消源。raw manifest留运维备份，不放研究证据。

在正常自动审批下，受管预检确认同run/三身份、server计数1/3并留一次回退余量；本机和公网首页/health/ready/能力报告8项通过。仅应用两源+manifest，原restart_app一次，stop/start维护0、prepare0、回退0。**08:14:59发布后8项核验通过**，无TLS/网络改动或附加重载。D2 main原观察接线由限定AST保留；第46轮取消两源、D1 router、连接HTML及其他666文件、配置保持。

同run `1ddea3b8913b4cad836b9a9df82df398`，监督器14656/隧道38780保持；应用43564→44132（created=134383976862852323），server/tunnel=2/0。greenagent.top、data-prod、8001、命名隧道和网络保持；能力报告仍如实标未观察到的agent/travel未知，没有付费预热。发布前、复制前及发布后固定协议只读检查均无新记录；没有生产迁移、账号/chat或新增真实模型/地图请求。

本轮包装器在预检/复制前/最终核验检查协议；回退在恢复旧main前再次检查。若期间出现新协议数据或unknown，**拒绝恢复无守卫旧main**，保留当前源码并报需要处理，不能删数据换取恢复。14项演练包括该拒绝路径及unknown预检、精确回退/新增helper SHA不符不得删除、身份漂移/过渡状态与余量。实际未发生此数据变更，也未真实回退；不将演练写成实测回退。

[发布回执](evidence/architecture-loop47/publish-record.json)、[最终结果](evidence/architecture-loop47/cycle47-result.json)、[证据清单](evidence/architecture-loop47/evidence-manifest.json)。49个证据文件SHA已逐一核验；包含公开source、限定差异、合成测试、只读固定报告及公开健康响应，排除raw manifest、DB、.env、生产日志、对话/定位/私有产物。

## 当前边界与下一步

第45轮只读预检现已在这一旧版Web/CLI启动和本轮发布/回退路径真正消费；不等于完整兼容性/停写协议完成。root Run/command及其他累计架构仍未整包上线，新执行器需自己的有限候选和完整依赖验收。缺数据库的新安装会拒启动，需独立且明确的空库准备，不能静默创建。

当前server计数2/3，只余一次软件加载额度，**无法同时预留另一次发布与回退**；不改计数，不沿用旧D2同意重开维护。后续可继续独立本地工作；有具体可审候选再按既定流程处理新维护授权，不能泛称用户仅允许三次部署。本次无额外审批拒绝或必须用户回复的事项，不重复催问D2。

A03/A11本切片实现、验证、发布证据齐备，完整11项仍未验收。保留SDK真实退出、完整队列/恢复/保留/跨库、任务级独立质量、检索/Jev20题先审、新真实载荷/预算、地图安全控制台与自然人测量依赖；不声称实测收益，automation ACTIVE。
