# 最新城市游没有地图及低碳方案：只读诊断记录

日期：2026-10-29起，2026-10-30完成（Asia/Shanghai）。状态：**已实现、验收并发布；10月30日08:50:45本地/公网及真实浏览器核验通过**。用户请求拉取最新一次对话并解释，随后要求“全部上线/继续上线”。已先读PROJECT_MEMORY及前一行程发布记录。

## 实际读取与证据

- SQLite URI mode=ro读取`data-prod/short_term.db`最新updated_at会话及同会话`dialogue_state.db`，时间23:12:26，2消息。用户提供一目的城市和两日时长，没有出发地；助手给两日景点文字、一般低碳建议和单位距离表。脱敏结构见[latest-conversation-diagnosis.json](evidence/itinerary-map-lowcarbon-20261029/latest-conversation-diagnosis.json)，未归档原文/城市/owner/cid/定位。
- 持久状态为travel/plan/new、rules/itinerary_request、task v1、2日助手建议，未确认日序停靠点、无原始出发地。STM两条metadata都为空；不能只凭空metadata推断即时回复无地图，另由已发布handler合同确认未返回routes/坐标。
- 当前release源码确认`core.py:2948–2950`行程早于TravelPlanningTool返回；`:2929–2930`无routes/polyline，前端`index.html:3983/3987/4140`及`travel-map.js:133–138`因此不显示地图。没有localhost专用限制。
- 碳表是`:2835`按1km逐方式生成，并非此次路线测距/比较；历史地区/年份投影不完整。正文“无来源”和附表有来源的矛盾实际存在。
- 纯合成最终prompt探针（DATA_DIR隔离、LLM_MOCK=true、不调用模型）：retrieved_knowledge有sentinel正文，最终prompt有标题无正文；显式rag_context对照有正文。原因是`llm/client.py:2135–2142`只从retrieved_knowledge取来源，正文来自默认空rag_context。证据[prompt-content-probe.json](evidence/itinerary-map-lowcarbon-20261029/prompt-content-probe.json)，含相关release SHA。
- 协作代理实际只读核查历史路径：`core.py:581/3545–3546`只保存正文，STM本身支持metadata；历史API透传，`index.html:3692–3693`又只恢复文字。确认独立的手动历史丢地图/比较卡问题。刷新新会话是既定规则，不能据此改成旧任务自动续接。

## 本地与公网核查

匿名GET并发检查`http://127.0.0.1:8001`及`https://greenagent.top`：ready成功，map/config均interactive=true、js_configured=true、static_map_available=true、code=OK；公开地标范围staticmap均200、image、37827字节。未打印JS key/密钥值，未访问真实用户定位或创建聊天。北京时间23:16:38结果见[public-map-probe.json](evidence/itinerary-map-lowcarbon-20261029/public-map-probe.json)。

初次脚本把响应与磁盘文件做原始SHA比较得false；随后实际二次请求检查Content-Type、长度和正文，确认磁盘CRLF经静态handler的read_text转LF，规范化换行后两端均与release一致。该检查误判保留为raw字段并更正normalized字段，不能把它当地图脚本错误部署。没有当前用户浏览器的真实DOM/网络录制，本轮证据证明服务/配置可用和handler缺数据，不等于证明任意手机交互地图均正常。

## 结论、方案与边界

不是“地图只能本地使用”。此次缺图的直接原因是行程handler没有地图/路线产物，而前端只渲染精确路线；低碳输出停在泛化建议和历史单位距离参考，没有景点间可执行线路和此行程比较；因子正文在上下文组装中丢失造成解释矛盾；历史另有结构化展示未保存/未恢复的双层缺口。

此前7文件发布确实修复任务续接并完成已记录验收，但未覆盖“目的地行程→景点核验→地图→交通比较→手动历史恢复”的完整产品结果。不能以424项通过替代该业务验收；本项是新确认的范围遗漏，未声称上一版已完成它。

具体设计见[城市行程地图与可执行低碳交通方案](../design/itinerary-map-lowcarbon-completion-2026-10-29.md)：目的城市限定POI；按日公共景点标点与相邻真实路线；单批预算和部分覆盖；同源地图；碳结构证据与最终prompt正文一致；展示快照与正文同事务、手动历史恢复，保留新会话/owner/cid/task/version合同。景点/酒店建议不得自动写画像；不猜私人起点、不用POI直线冒充道路、不把北京历史情景称为本地实测因子。

实际更改仅本项设计、脱敏调查JSON、实施记录和PROJECT_MEMORY索引。调查脚本环境仅作用于短命进程，未改生产环境文件、API配置、网络、release或数据。没有本项功能修复/部署、无须回退生产；后续按具体方案形成实现及候选后再记录验证和发布状态。

## 完整实现及发布授权

用户在确认前述仅诊断、未上线状态后明确要求“全部上线”，授权本方案相关实现、验收和发布。已先补实施接口/分工，再修改代码；不扩展到其他dirty工作区功能、不批量写生产旧历史或私人定位。本项完成后继续追加实际文件、测试、真实模型/公开地点/浏览器结果和发布状态。

## 2026-10-30实现及最终候选验收

用户又明确要求“继续上线”。实施只覆盖7个运行文件：core.py、context_pack.py、llm/client.py、新travel/journey.py及presentation.py、web/index.html和travel-map.js。候选从实际release复制，仅覆盖这7项，未带入工作区未发布的carbon.py/新因子。逐文件SHA在`.dev-run/itinerary-map-lowcarbon-20261029/candidate-sources.json`。已有源目录存在大量其他改动，禁止prepare/deploy整包上线。

已经实现：按日公共POI查询（citylimit=true/extensions=all、城市与行政码核对）、明确标记的助手同名/馆区候选与替代项、相邻真实路线/步骤/距离/时间/碳证据；45秒/24 HTTP/8地点/4段上限、每日3候选及部分覆盖；同task/签名/30分钟内未修改日程复用；公共展示快照与正文同事务保存、手动历史恢复、GPS及超大快照明确省略。地图有核验点即可显示，真实provider几何才画道路；POI ID转显示名称、未匹配原因中文显示。共享prompt正文与完整证据原子保留或明确省略，没有升级证据等级。未修改刷新新会话行为。

最终候选执行相关22个pytest模块，隔离DATA_DIR/LLM_MOCK=true，含本地HTTP并发测试：**542 collected，539通过、3现有provider opt-in跳过、无失败，16.82秒**，XML为`candidate-verified.xml`。此前失败材料保留：缺test-only agent.bat、旧每日上限断言及未加载计数截断问题已逐项纠正；最初真实POI试验也发现base缺adcode、泛称馆区歧义、修改第二天时第一天部分资料被不必要重查，这些都已修正后复验。不能把失败阶段当通过，也不把与其他专项重叠测试相加。

真实DeepSeek+高德公开合成行程验证：2次模型调用均有request_id、无错误、最终prompt包含因子正文；初始两日查询5个核验公共地点/3段真实交通，18次HTTP；修改第二天后task/goal和首日地图保持，复用1天、7次HTTP，仍5地点/3段。覆盖仍partial（有一个未唯一匹配地点及未包含私人起点/酒店），如实显示，不宣称整旅程总量或全部地点已核验。隔离STM重开快照保存成功，未调用普通私人路线provider；材料`live-model-provider.json`/`live-public-presentation.json`均为公共夹具，不是生产用户对话。

真实Edge最终候选390/1280测试通过，33个合成API请求、外网全阻断，覆盖点图/真实polyline、按日切换、步骤/未知数、历史恢复/旧历史/GPS/超限提示、XSS/迟到换号/新会话。结果`candidate-ui/result.json`，不是线上SDK验证。后端同shape集成覆盖增强聊天→真实parser→STM重开→快照；最终上线还需公网资源及实际浏览器地图核验。

本次发布使用既有受管stop/start，以便在服务停止期间原子替换跨模块文件，避免在途请求混用新旧模块；保留同release/data-prod/8001、固定greenagent.top及原命名配置。用户“全部上线/继续上线”覆盖本项发布，不再重复请求确认。先备份5旧文件+manifest、记2新文件不存在，确认原owned进程退出/8001释放后复制；任何停止清理失败中止。回退仅恢复本次7项/manifest，不回退生产新消息。实际发布状态在下节补录。

## 2026-10-30最终发布：完成

实际运行以下顺序，均使用项目venv；候选539通过/3跳过、真实模型地图及候选Edge结果同时作为发布前门槛：

```powershell
python .dev-run/itinerary-map-lowcarbon-20261029/publish.py check
python .dev-run/itinerary-map-lowcarbon-20261029/publish.py backup
python scripts/public_server.py stop
python .dev-run/itinerary-map-lowcarbon-20261029/publish.py apply
python scripts/public_server.py start
python .dev-run/itinerary-map-lowcarbon-20261029/verify.py
node .dev-run/itinerary-map-lowcarbon-20261029/verify_public_ui.cjs
```

停机前已有5旧文件及manifest备份，2新模块记不存在。旧监督器及其受管子进程已正常停止、无cleanup错误，复制器核对原监督器/应用/隧道退出及8001释放，再以同目录临时文件校验后replace，7项与manifest SHA全部匹配候选。没有执行整包prepare/deploy，**651个非目标发布文件**及.env.prod、release.json、network.json、命名隧道配置和控制脚本SHA保持。候选未引入工作区未发布交通因子/家庭等其他代码。

实际旧监督器41484、应用47348、停止时隧道28284（先前运行期有原watchdog恢复，不能声称隧道始终是旧PID）；08:47:33停止完成，08:47:36新监督器5744启动，新应用39840、原命名模式新隧道49412，固定`https://greenagent.top`、同release/data-prod/8001。新run_id=53f3bec411cf4e17a825f7cd4b5cf5a3，server/tunnel重启计数自然初始化0；未修改计数/上限、系统代理、路由或DNS。

首次匿名完整检查ready已就绪，但问卷接口触发延迟初始化，25秒客户端等待超时；实际应用随后完成初始化，旧客户端断开产生ConnectionAborted日志。保存`deployment-initial-cold-start.json`，不隐去初次失败。带默认Python UA的短探针另遇Cloudflare403；正常浏览器UA的实际Edge及完整核验成功，未修改Cloudflare配置或访问控制。08:50:45最终复验本地/公网均通过：ready=true/200、问卷region_select/34地区/其他120字、旧问卷资源SHA保持、新地图脚本20261029.3与release按换行规范化一致、公开地标坐标转换/反查gcj02/无error/stored=false、静态地图image/37827字节/no-store。启动延迟不是本次地图产物缺失，首次冷初始化限制如实保留。

另外用真实Edge在**固定公网域名**加载已发布UI，无账号登录，在客户端DOM临时挂载前述真实模型+高德取得的公开行程资料：按日页签、真实公共地点、实际路线方案和公网高德静态图片全部显示，390宽度下无pageerror。该检查证明公网实际渲染/底图链路可用，不等于向生产提交测试聊天；无生产账号、合成聊天、私人位置或批量旧任务迁移。证据`public-ui-verification.json`与`public-map-mobile.png`。候选历史测试与公网渲染证据分开，不冒充真实自然人端到端验收。

备份及回退：`.dev-run/itinerary-map-lowcarbon-20261029/release-backup/`，精确before/after SHA及新旧进程记录在`publish-record.json`。本次没有回退。必要时受管stop并验证owned身份/端口释放后，执行同目录`publish.py rollback`恢复5旧文件/manifest、移除2新增模块，再既有start和ready/公网核验；保留发布后用户消息。脱敏归档[验收](evidence/itinerary-map-lowcarbon-20261029/acceptance.json)、[发布](evidence/itinerary-map-lowcarbon-20261029/deployment.json)，全部密钥未输出或归档。

中断后只读status复核仍running、local_ready=true、同run/PID，未重复发布或重启。任务完成。旧文字历史不会自动产生从前没有保存的地图；重新生成的公共行程才有展示快照，GPS/超限省略、地点候选尚待确认、部分覆盖及历史碳情景局限保持。不得宣称所有景点均匹配、整趟旅行实际减排已测量，或所有自然语言/手机均已完美验证。
