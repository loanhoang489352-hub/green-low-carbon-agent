# 第44轮：能力报告限定发布失败，已回退并验证旧版

2026-11-05，Asia/Shanghai。承接[设计](../design/agent-capability-limited-release-loop44.md)及第43轮，工作目录`.dev-run/architecture-loop44`，研究证据`evidence/architecture-loop44/`。本轮已结束执行，目标未完成；11项及automation ACTIVE。

## 实现与候选

未新增产品行为代码：选择首两轮已有能力观察的最小5源闭包，从实际release 20261013-002655-93aa2b构建。main只加初始化代数/成功失败观察，system只加ready范围/报告URL/新GET；另三纯观察helper新增。限定AST证明main其余部分、system非本批逻辑保持，root尚未发布的chat-commands资源接线明确排除。保原ready判定/状态及HTML/地图/Wiki/候选确认/硬守卫/历史，不发新真实模型/地图请求，不改Jev先审范围。

候选排除所有data/reports/logs、DB/.env和用户产物；生产非目标662文件仅路径散列+内容SHA保护，生产.env仅本地散列、未解析或归档。备份两个旧源和旧manifest，三个新源原先不存在；原始manifest仅留本机操作区，未进研究材料。既有dirty及累计71产品源SHA保持。

## 验证及失败保留

统一`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop44/run_candidate.py`，子进程隔离DATA_DIR/账号、LLM_MOCK、rules/Jev off，移除继承服务密钥并用合成占位；进程audit hook在实际DNS/connect之前拒绝非loopback。27模块554项首轮548过2失败4旧跳过、10警告176.53秒；原日志/XML及测试SHA保留。隔离原release用`--baseline`单跑两项，2项均同样失败（6.18秒）：旧测试误期望缺消息报错英文、误期望data-prod完全空。

只修旧测试为活动入口精确中文报错和唯一种子知识路径/字节/无DB检查，没改变产品语言或控制器，也未放宽为任意值。最终同一554项550过4旧跳过10警告121.01秒。32项能力合同含2新增实际localhost HTTP；测试边界19次本机connect、8次非本机getaddrinfo全部在执行前阻断，精确归于旧真实AMap冒烟且该项跳过；真实服务调用0，不将旧4跳过当真实验收。HF依赖离线，原始RAG 30秒导入栈保留，不据此冒称外网根因。

受管控制器原件及43项restart合同在集合内；操作wrapper最初5组合成发布/回退/漂移/拒绝删异物演练通过。以下实操失败后，补只读就绪最多3次0.3秒复核及每次安全快照；身份/运行/模式/计数改变立即拒绝，原控制器2秒超时不改。扩大8项首轮全失败是新文件写入夹具不支持list，原日志/XML/源留存；只修夹具序列化后8项通过4.38秒。补强工具仅本地验证，未再次对生产执行。

## 实际发布与恢复

先前D1和连接修复仍为成功发布基线。当前run d61d1ded6c164f6b99a74222da7cb4be，预检监督器24464、app36612、tunnel26848，server/tunnel计数0/2；隧道两次为本轮开始前监督器自动恢复，与旧42160身份不同。发布前8个本机/公网首页、health、ready、能力接口404均通过，候选/目标SHA/备份/配置/非目标及至少两次app加载余量通过。

正常审批下只替换5源及manifest，用原restart_app完整身份/监听保护加载一次。restart_app返回后的连续status断言失败，按预定备份回退，精确恢复两旧源/旧manifest并删除三本次新源，再受管加载一次。回退后的连续status同样断言失败，脚本保存failed_safe_rollback_requires_inspection并停止全部控制，没有绕过或第三次重启。

原wrapper未保存失败status细项与中间app身份，不能还原该次具体HTTP错误或断言产品初始化故障。随后只读检查在UTC09:41:56完成：旧源5个存在/不存在状态、旧manifest、全部662非目标及配置SHA保持；本机/公网首页严格既有CF标签归一匹配，health/ready均200，能力接口404。现有监督器24464/tunnel26848与同run/域名/data-prod/8001保持，app30368，计数server2/tunnel2；身份真实核对、旧版恢复验证通过。后续状态文件仅是观察，不当未来活性承诺。原日志尾脱敏提取没有HTTP就绪条目，不能拿其空结果解释两次断言。

**部署结论：本轮候选未成功上线，已回退并核验官网旧版正常。**设计、候选实现/本地验证完成；发布与完整A11验收未完成。旧manifest SHA仍为0f530a11425b3e1b810d9836305156069da1c9d582241605d41d8b20b97201f1；D1 router 09c2d65a…与连接HTML 0fc82ca5…保持。

## 待办与具体决策

|编号|具体范围|影响与预算|状态|
|---|---|---|---|
|D2|同一5源能力报告，正常审批后最多一次受管维护停启监督器/重连同名隧道，在新维护周期加载；失败按原备份最多一次app回退加载|网站短暂中断、在途请求可能重试；保域名/data-prod/8001/网络/非目标；新增真实模型地图载荷及预算均0|待用户明确同意/拒绝/修改；未执行|

本轮计划一次发布和一次回退均已用，当前app2/3仅余一次，无法同时保留发布+回退余量；不手改计数或把旧D1批准扩成新维护同意。可复核目标SHA见下方及next-maintenance-review.json。后续执行前重新核对全部证据、当前身份、备份/SHA并按受管机制审批；旧额外监听族审查不重试。等待该决定期间可继续其他独立架构缺口。

任务级门禁/独立质量、真实provider新预算、完整环境/恢复/取消回退、A01–A10与A11剩余工作、检索/Jev20题先审、自然人实测、动态地图安全控制台仍待。没有把元数据或合成测试当真实收益，未关闭automation。

|候选目标|SHA256|
|---|---|
|src/main.py|1b8e04be80b7b1393635e9865512aaf345934b5e382a40fb67c15a8a88c6acc1|
|src/server/routers/system.py|4400cdf4b67caaf62e7d733156e46aea44ea14b48807353358ac5c96e4cc1399|
|src/server/capabilities.py|d621c6668dadbf365f9600fa477cbc8916702edacf4c12e0129846fc1ecfe0d3|
|src/server/startup_observations.py|973cc7a75b418b385be38e291e7f72a5e1ea4598efe7116ae2ba530217451c70|
|src/server/capability_probe.py|88ab2b65ed35adf20da7ebbb568977b54f1da7922202141b4e8cb75ab8367bcd|

精确XML、首次失败、实际操作脚本、回退HTTP、限定diff、公开runtime与逐文件证据SHA均封存在本轮证据目录；不封存生产原始manifest、数据、.env、日志正文或用户路径。
