# 最新行程上下文：诊断与修复实施记录

日期：2026-10-29。用户要求自行调查最新一次对话、说明方案后由其审批执行。已读项目记忆及当前release，不以工作区代码替代线上。后续问卷两项修改独立授权，不代表批准修复本问题。

只读生产最新会话14:29–14:32，6条消息：完整两天行程后，只补充第二天目的城市，返回缺起终点模板。只归档结构，不保存原文、站点、目的城市、用户ID或会话ID。原消息仍存在；状态中原目标被短补充替换、更新列表为空，last_decision为travel/plan/continue、Jev0.97。实际读取两个SQLite均URI mode=ro，未写生产消息或状态。

隔离诊断采用另组公共城市和合成owner/session、已发布源目录、LLM_MOCK=true；纯advance_state和__new__出行处理器不触发真实模型、地图或生产写入。结果：原请求kind=itinerary，短补充kind=unknown，task_id变化，goal覆盖，updates=0，通用缺起终点模板复现。JSON见[evidence/itinerary-followup-20261029/synthetic-diagnosis.json](evidence/itinerary-followup-20261029/synthetic-diagnosis.json)。这是故障复现，不是修复验收通过。

[具体方案与反例](../design/itinerary-followup-diagnosis-2026-10-29.md)：结构化行程patch、日序/总时长分开、跨路由统一续接、合并后再分派、保留task_id与原始目标、只重算受影响段；对新旅程、即时导航、假设、历史和他人主体避免误合并。协作代理仅基于脱敏证据/代码摘要作反例审查，不是独立执行或外部认证。

用户后来回复“继续”，已批准实施。当前状态：**7文件修复及最终候选验收完成；用户随后明确回复“上线修复”，已按范围发布并受管重启，23:08:56（北京时间）本地/公网核验通过**。此前已批准地图出口修复已完成线上验证，和本项任务承接故障属于不同问题。

已新增结构化行程变更、同owner/cid/task/version检查、原目标及天数保留、合并后分派、局部建议保存及旧目标有界恢复。工作区首轮244通过3跳过；6文件隔离候选联合334通过3跳过。均非完整项目全测，且不能代表追加审查通过。

新协作代理实际读取代码并执行隔离探针，追加13项回归得到12失败、1通过：包含真实双线程旧回答覆盖新状态、多日混写、取消地点反向加入、日序导航误分派、返回目的地/标题内建议丢失、取消后旧目标恢复越界。RED证据`.dev-run/itinerary-review-regressions/red.xml`；初次临时目录setup错误另存，不作为故障结论。正在按设计补完整轮次账号串行及解析/恢复边界。先前只给代码摘要的代理意见与本次实际执行审查须区分。

真实模型公开城市合成探针结果已写`.dev-run/itinerary-followup-20261029/live-model-probe.json`；最终结果以下方复验为准，不能用模型调用成功代替全部边界正确。没有生产用户消息/状态迁移或新发布。

## 最终实现与验收

已修正审查所见并发覆盖、取消地点误加入、导航误分派、多日混写、返程站点与标题内活动丢失、取消/新路线后越界恢复；其后追加的“最后一天与明确日序混写”、旧目标恢复时首日建议丢失也已修正。20项实际协作执行审查全部通过，最终证据`.dev-run/itinerary-review-regressions/final.xml`；此前RED结果保留，不以最初334项回归代替最终验收。

7运行文件见设计末节。行程模型保留原goal、出发点、总天数、日序城市及建议来源；更新绑定owner/cid/task/version，保持同一task_id，修改及依赖段失效，未改日程保留。合并先于行程/导航分派；旧状态只在活动同会话内有界懒恢复。新增单进程按账号/状态库的完整轮次锁，等待支持位置或关键字传入的取消事件、异常释放、不同账号并行；不是跨进程CAS。模糊多日修改先澄清，假设、历史及他人行程不提交事实修改。

最终候选由已发布目录复制，仅覆盖这7文件，清单`.dev-run/itinerary-followup-20261029/candidate-sources.json`。候选与工作区7项SHA一致，当前release的5个既有文件与发布前SHA一致、2新增文件仍不存在。未引入其他dirty工作区文件。

实际回归在候选目录执行，`DATA_DIR=.dev-run/itinerary-followup-20261029/accepted-data-final`、`LLM_MOCK=true`，使用项目venv：

```powershell
python -m pytest tests/test_itinerary_followup_20261029.py tests/test_itinerary_review_regressions_20261029.py tests/test_travel_request_20261022.py tests/test_travel_experience_20261028.py tests/test_travel_recovery_20261029.py tests/test_experience_chat_entry_20261028.py tests/test_task_context_20261022.py tests/test_understanding.py tests/test_context_pack_logic_20261023.py tests/test_logic_integration_20261023.py tests/test_multiturn_task_repair.py tests/test_experience_core_20261028.py tests/test_profile_context_core_20261022.py tests/test_chat_concurrency.py tests/test_chat_context_trace.py tests/test_conv_history_cancel_stream.py tests/test_multiturn_context_contract.py -q --basetemp=D:/green-agent/.dev-run/itinerary-followup-20261029/accepted-temp-final --junitxml=../candidate-final.xml
```

结果：**427 collected，424 passed、3 skipped、0失败/错误，33.41秒**。20项审查已包含在424中，不相加。3跳过为旧真实provider opt-in测试，不计通过；另有既有datetime.utcnow弃用警告。前一次沙箱候选422通过3跳过2失败为localhost套接字被限制（WinError10013），保留`candidate-accepted.xml`；允许临时本地HTTP端口后重跑完整同组得上述最终结果，没有为此改应用实现。`git diff --check`通过，仅LF/CRLF提示。该结果为相关联合组，不称全项目全测。

真实模型复验使用最终候选、独立合成store、公开城市及站点，经实际build_chat_prompt与DeepSeek deepseek-chat完成**4次调用**：初始两天行程、第二天改城市、再次替换、追加城市并返程。检查原task_id/goal/出发点/两天约束/首日建议保留、目标城市更新、行程分支和不重复询问通用起终点全部通过；4调用均有request_id且无错误。地图provider调用0次，确认行程修改未索要GPS或伪造实时线路。它是实际模型公开夹具验证，未覆盖生产账户选定模型、完整浏览器用户旅程或总体自然语言成功率。

脱敏总结及源码/JUnit SHA见[evidence/itinerary-followup-20261029/acceptance.json](evidence/itinerary-followup-20261029/acceptance.json)。完整XML和公开夹具输出保留`.dev-run/itinerary-followup-20261029/`，没有真实用户原文、账号、精确定位或密钥。

## 发布前状态、回退与下一步（保留当时记录）

**未发布**。已完成可审查的7文件候选和`.dev-run/itinerary-followup-20261029/release-plan.json`。当前监督器app重启计数3达到原上限，本次需批准既有受管stop/start，连同监督器及同命名隧道一起重启；此前app-only批准不自动扩展为此操作。固定greenagent.top、现有命名配置、.env.prod及data-prod保持，短暂中断需明确告知。没有修改计数、重启限额、整机网络或启动额外应用实例。

批准后复核SHA/命名配置，备份7项和manifest，受管停止并确认原进程退出及8001释放，再仅覆盖7项、更新manifest、受管启动；等待本地ready、命名隧道连接和公网核验后才能记已发布。停止或清理失败即中止，不强杀无关进程。不运行prepare/deploy，避免把其他未发布工作区改动带入。回退恢复5旧文件/manifest并仅移除2新模块，保留发布后的用户数据，再受管启动和核验。当前备份与生产覆盖尚未执行，后续结果须追加本记录。

### 发布授权与执行起点

用户在上述范围与短暂中断说明后明确回复“上线修复”。该授权覆盖本次7文件及监督器、应用、原命名隧道的既有stop/start；不再重复索取批准。开始前重读记忆/设计/实施记录，复核候选与release基线，先创建逐文件和manifest备份；配置只记录SHA以核对保持，原始密钥不输出或归档。后续如出现停止/清理错误即按合同中止，或对已复制文件执行同范围回退；最终实际结果续录。

### 最终发布结果：已上线

2026-10-29北京时间23:08:56完成最终核验。实际按顺序执行：

```powershell
python .dev-run/itinerary-followup-20261029/publish.py check
python .dev-run/itinerary-followup-20261029/publish.py backup
python scripts/public_server.py stop
python .dev-run/itinerary-followup-20261029/publish.py apply
python scripts/public_server.py start
python scripts/public_server.py status
python .dev-run/itinerary-followup-20261029/verify.py
```

均使用`D:/green-agent/.venv/Scripts/python.exe`；受管控制和网络核验在已有明确发布授权下执行。check通过；backup保存5个既有文件及manifest、记录2新增模块原本不存在；stop正常返回stopped，无cleanup_errors。apply先验证旧监督器/应用/隧道身份均已退出、8001空闲，随后7项复制与manifest逐项SHA通过，649个非目标发布文件及受保护配置校验保持。没有执行prepare/deploy、未带入其他工作区改动。

实际目标仍是`.public-run/releases/20261013-002655-93aa2b`、`data-prod`、8001及`https://greenagent.top`命名隧道。新监督器PID41484、应用47348、隧道43104，run_id已变化，三者身份有效；新监督器重启计数自然初始化server=0/tunnel=0，未编辑计数或限额。旧服务23:04:39确认停止，新监督器23:07:11启动；start返回starting后继续等至status=running、local_ready=true及命名边缘连接成功，再进行公网核验，不以starting宣称完成。

本地和公网匿名验证均通过：ready200/ready=true；首页版本资源20261029.2，问卷仍region_select、34地区、“其他”及120字上限，JS/CSS内容SHA与问卷已发布候选一致；公开地标合成坐标的转换/反查200、gcj02、无error_code、城市/地址可用且stored=false；静态地图200、image类型、37827字节、no-store。没有创建生产测试账号、提交生产合成聊天、写私人定位或批量迁移旧任务；正常服务启动与运行自身的操作状态写入不等于生产数据库从未变化。

`.env.prod`、`.public-run/release.json`、network.json、cloudflared-config.yml及控制脚本SHA均保持。7项发布文件和manifest最终再次验证通过；649个其他发布文件全量SHA保持。问卷、页面及地图未受本次7文件发布影响。原有424通过/3跳过、20项审查和4轮模型证据不与发布匿名检查相加成新的测试总数。

备份：`.dev-run/itinerary-followup-20261029/release-backup/`；逐项before/after SHA、旧/新进程身份及状态见同目录`publish-record.json`，候选清单与release-plan.json已标记published_restarted_verified。脱敏结果及备份SHA归档[evidence/itinerary-followup-20261029/deployment.json](evidence/itinerary-followup-20261029/deployment.json)。原始密钥未输出或写入普通文档。

本次无回退。需要回退时按受管stop→确认进程退出/8001释放→`publish.py rollback`恢复5旧文件/manifest及移除2新增模块→既有start→ready/公网核验执行，不回退用户数据。部署辅助脚本经协作只读检查；其copy2中断产生半文件时需对已知目标按备份受控恢复，不能把正常前后SHA检查失败误作继续启动依据；本次复制未中断且7项均校验成功。

本项已完成修复、候选验收和部署；保留单进程锁、多日歧义先澄清、真实用户大样本及独立领域专家未认证等既述边界。后续若有新反例，先按同会话trace/状态与脱敏材料诊断，不宣称所有上下文错误已经普遍消除。
