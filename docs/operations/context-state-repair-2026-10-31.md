# 最新上下文故障：诊断、修复与验收

日期：2026-10-31（Asia/Shanghai）。当前状态：**13个运行文件已实现、验收并发布；08:22:57北京时间本地/固定公网核验通过**。独立候选652通过/3跳过，真实模型与地图公开夹具通过。先读PROJECT_MEMORY与前两轮行程实施记录；[先行方案](../design/context-state-investigation-2026-10-31.md)已在调查和实施前分别写明边界。用户随后明确要求“继续修复”“继续”，延续本会话全部上线要求完成交付；具体过程与限制见末节。

## 最新生产事实与直接根因

实际release仍为`.public-run/releases/20261013-002655-93aa2b`。SQLite URI mode=ro读取最近4次会话；最新整体为10月30日14:01:49家庭偏好更新，最近旅行为09:07:20的两轮行程。两者各4条消息仍在，state.recent也各4条，不是原始历史已清空。前轮7个发布文件SHA仍一致。普通材料仅保留字段存在性、时间与逻辑结果，不归档真实消息、地点、owner/cid、GPS、报告链接或密钥。[结构证据](evidence/context-latest-20261031/diagnosis.json)。

- 家庭：task v2保留原goal、updates含本轮补充，解释已承认舒适偏好，但实际标题及解释前的措施完全不变。外层旧hint解析器能识别系统快捷句，真正执行的conversation_facts/domain_mining规则却不接受其前缀，得到空patch，planner继续用旧easy。问题在明确偏好→typed priority，不在模型没看见消息。
- 旅行：最新决策确为Jev的travel/plan/continue，choice=travel_plan、confidence=0.83；goal和last_requests都变成短补充，updates空、itinerary/task_kind消失，返回缺起终点模板。线上展示快照不保留task_id，故不能从生产证据直接比较初始ID；新建ID的机制由源码和独立合成执行证明，diagnosis中此项为null而非伪称观测到。
- `routing/jev.py`将基于上轮修改参数纳入travel_plan，但`task_context.py`仅update/resume算原任务续接；plan+continue新建envelope，`demand.py`同时替换last_requests。`itinerary.py`原只消费日序/时长patch，core随后仅解析短句并在工具调用前早返。合成执行即使分类器看见原城市，仍复现任务/goal丢失，工具调用0次。
- 原行程地图另有城市污染：base_city含叙述前缀，6个地点均未核验。公共合成provider返回完整正确POI也被拒绝，证明上游字段污染足以造成0点，不以放宽城市核验掩盖。
- 普通路线原来只有goal/updates，没有统一起终点槽位；ReAct只强制身份/城市/定位，Skill仅读metadata且曾默认当前位置/整句目的地。它们属于另行可证的执行合同缺口，最新旅行实例本身尚未走到Skill。

## 对四项猜测的核实

已有SQLite会话State与行程结构，覆盖不完整；没有“每轮清空messages、第二轮只召回向量”的机制。线上STM逐轮同事务追加，最多50消息、保留180天，提示投影默认最近3轮/1600估算token，更早内容用规则提取摘要；整合达到阈值才加写长期记忆，不删除STM。新的STM reader能读回首轮，禁用向量仍进入第二轮最终prompt。8033字公共合成长消息中间槽位可被头尾投影省略，是真实风险，但不将其冒充本次两轮故障直接根因。

Skill并无统一的“独立LLM窗口”解释：此旅行Skill同进程直接调工具，history并不自动成为工具参数。应把必填业务字段由State确定性注入，不能靠扩窗口或向量补救。

三组原始公开合成脚本及报告已归档`evidence/context-latest-20261031/{state,prompt,energy}-{probe.py,result.json}`，各自禁止网络，未读取生产DB。Jev HTTP返回为stub：该短命进程LLM_MOCK=false仅为执行真实选择器分支，非真实Jev调用；另外两组mock=true。不能把合成外部响应写成生产再次复现或真实模型测试。

## 实际实现

运行文件13项：core.py、tool_dispatcher.py、user_profile/conversation_facts.py、新energy/task_state.py、routing/demand.py/jev.py/router.py/task_context.py、skills/builtin.py、travel/itinerary.py/journey.py/request.py、新travel/state.py。逐项SHA、release基线及工作区备份见[候选清单](evidence/context-latest-20261031/acceptance.json)。从实际release复制独立候选，不包含未发布的carbon.py/新因子或其他dirty功能。

Travel request_state保存有来源的kind/origin/destination/city/days/mode/住宿委托及缺失字段，绑定现有owner/cid/task/version。续接先抽取patch再合并，保留原目标、未改行程；完整新路线、明确新行程、取消和换会话保持隔离。Jev/备用分类器收到有界结构化投影，直接handler从同一合并State生成TravelRequest。城市用既有2023离线行政区快照规范化，无法唯一规范化保持未知，不往城市过滤器传叙述前缀。

ReAct和快捷Skill入口每次从当前store构造可信travel_task，校验归属/版本后填入必填参数；不将itinerary目的城市当精确导航终点、不猜当前位置或用整条命令当地址。显式用户完整新路线命令仍可发起不同路线。普通路线缺参只依有效State判断。

家庭使用同一个保守偏好解析器，支持系统自己生成的快捷句并保持否定、假设、引用、他人、冲突边界。typed priority_constraint先入任务，再传给planner；任务偏好优于旧画像，有效本轮更正优先。所有恢复/问卷入口在handler内部消费同一task约束，不靠LLM改标题掩盖实际措施。

已有旧坏状态采用同会话有界按需恢复，无批量迁移；旧energy更新文本仅投影成任务约束，不重新当作永久画像事实。补起点/住宿不改变市内景点时保留相同地图（含已说明部分覆盖），改方式时真实路线结果受mode约束。工具当前内部仍可能取多方式后筛选，不宣称仅查询指定方式的API。

## 验证结果与失败留痕

最终25模块在独立候选执行：**655 collected，652通过、3现有provider opt-in跳过、0失败/错误，19.09秒，18个既有utcnow弃用警告**。[JUnit](evidence/context-latest-20261031/final.xml)。33项新增业务回归包含在652内，不与之前26/32/594或旧专项相加。

命令（使用项目venv，隔离DATA_DIR与LLM_MOCK=true）：

```powershell
python -m pytest tests/test_context_state_entry_20261031.py tests/test_itinerary_map_entry_20261029.py tests/test_itinerary_journey_20261029.py tests/test_prompt_presentation_20261029.py tests/test_itinerary_followup_20261029.py tests/test_itinerary_review_regressions_20261029.py tests/test_travel_request_20261022.py tests/test_travel_experience_20261028.py tests/test_travel_recovery_20261029.py tests/test_experience_chat_entry_20261028.py tests/test_task_context_20261022.py tests/test_understanding.py tests/test_context_pack_logic_20261023.py tests/test_logic_integration_20261023.py tests/test_multiturn_task_repair.py tests/test_experience_core_20261028.py tests/test_profile_context_core_20261022.py tests/test_chat_concurrency.py tests/test_chat_context_trace.py tests/test_conv_history_cancel_stream.py tests/test_multiturn_context_contract.py tests/test_tool_runtime_logic_20261023.py tests/test_profile_context_facts_20261022.py tests/test_energy_personalization.py tests/test_profile_domains.py -q --basetemp=D:/green-agent/.dev-run/context-latest-20261031/final-temp --junitxml=../final.xml
```

验证包括真实增强聊天→State→provider parser→持久化、去掉历史投影后仍取起终点、仅公交返回措施约束、原任务/首日地图保留、旧坏状态恢复与边界停止、真实Skill/dispatcher参数、舒适方案实际去除影响舒适的措施、陈旧画像及跨账号/会话保护。

首次联合628项为616通过/3跳过/9失败：4项旅行/旧夹具、2项沙箱本地socket限制、3项扩展旧Skill合规检查。旅行实现已修正“晚上回”误判历史及日序改城市污染全程；两项旧兼容测试改为显式种入旧坏持久形状，保留恢复断言，因修复后的updater不能再用作制造旧bug的工具。允许隔离本地HTTP后并发组全通过。旧Skill合规组要求早已2.0的旅行Skill仍为1.0，另需release未打包的test-only eval_skills，未纳入最终25模块、不算通过；新真实Skill执行与工具Runtime测试已包含。原失败XML保留。后续新恢复/方式测试先2失败，分别修正住宿委托遇新路线边界的恢复规则，以及澄清工具内部多方式后筛选的既有合同，最终实际结果约束通过。

真实DeepSeek+高德公开合成行程用`live_probe.py`执行2次：3/4地点、1/2相邻段，覆盖partial；第二轮同task/goal、规范城市、新origin、住宿委托均保留，无通用缺参追问，首日地图完全保持，复用2天/0新增HTTP。2调用有request_id、无错误，最终prompt有历史碳因子正文；私有起点的精确路线调用0，无生产账号/聊天/定位写入。[真实验收](evidence/context-latest-20261031/real-model-map-acceptance.json)。第一轮真实试验2地点0交通段且首日重查，不能算通过；已保留before-public-fixture-refinement材料，随后修正无关地图重查并把公开夹具限定为明确景点，未伪称全部地点匹配。共4次模型调用，最终验收只采用后2次，不将失败阶段相加。

## 发布与回退

工作区13运行文件与候选SHA一致；另同步1个新增回归文件、2个旧恢复夹具修订，备份`.dev-run/context-latest-20261031/workspace-backup`。此时线上仍未改。后续只允许限定13文件/manifest发布，备份11旧文件/manifest、记录2新模块原不存在，保持固定域名、data-prod、8001及配置；受管停止确认owned进程退出后原子替换，再受管启动核验，不修改重启限额或系统网络，不整包prepare/deploy。

回退恢复本次11旧文件/manifest、移除2新增模块，保留发布后用户消息；任何清理/归属/基线SHA失败中止。真实用户全链路、所有自然语言/手机、整程实际减排和独立领域认证均未由此证明。最终部署动作与结果必须另行续录，不能以测试通过或用户“继续”文字直接把状态写成已上线。

## 最终发布：已完成

先核对实际status，原监督器5744已不存活、本地ready=false；原状态文件曾写running，不能据其声称服务仍在运行。本轮未调查其停止原因。定向发布预检查与备份完成，受管stop返回not_running、未向无关进程发信号；复制器再次核对原owned身份退出、8001未占用后才apply。没有为了此次修复先中断一个正在运行的原监督器。

实际命令（项目venv，自动审批允许本范围受管操作，没有被拒后绕过）：

```powershell
python .dev-run/context-latest-20261031/publish.py check
python .dev-run/context-latest-20261031/publish.py backup
python scripts/public_server.py stop
python .dev-run/context-latest-20261031/publish.py apply
python scripts/public_server.py start
python scripts/public_server.py status
python .dev-run/context-latest-20261031/verify.py
```

备份成功后才执行apply：11旧文件+manifest、2新增模块原不存在；13项复制与manifest SHA一致。**647个非目标发布文件**、.env.prod、release.json、network.json、命名隧道配置和public_server.py SHA保持。未执行整包prepare/deploy，未修改系统代理/DNS/路由、密钥、重启次数上限，未批量迁移生产会话/画像/GPS或写测试聊天。实际服务启动自身的运行状态写入不等于生产数据字节绝对不变。

08:21:24启动新run=2220e2d1532046dd9b6374bb3c641ec6，监督器13132、应用10820、原命名隧道4616；同release、data-prod、8001及https://greenagent.top。自然初始化server/tunnel重启计数均0，无手工改数。starting后继续检查到running、全部owned身份存活及边缘连接成功。

首次匿名核验本地/公网ready已true，问卷lazy初始化均超过25秒而超时；保留[初次失败](evidence/context-latest-20261031/deployment-initial-cold-start.json)。没有因此重复发布或重启。单独只读较长等待问卷返回200后，**08:22:57最终完整复验通过**：本地/公网ready、原地区选择/其他120字问卷及资源、新前轮地图脚本、首页均正确；公开地标坐标转换/反查200/gcj02/无错误/stored=false、静态地图200/image37827字节/no-store。13文件+manifest、647非目标文件和受保护配置全部再核对一致。[最终发布证据](evidence/context-latest-20261031/deployment.json)。本轮无前端变化，没有冒称额外真机/浏览器端到端测试。

备份与回退入口`.dev-run/context-latest-20261031/release-backup/`及`publish-record.json`；需要时受管stop并确认owned退出/8001释放，再`publish.py rollback`恢复11旧文件/manifest、移除2新模块，start后重复匿名核验，保留发布后用户消息。本次没有回退。

任务已完成实现、验收、部署及本地/公网检查。旧回复正文不改写；用户手动打开原历史对话并发下一条消息时才执行同会话按需恢复，刷新仍按既定规则开启新会话。部分地点/路段未核验和历史碳情景局限保持，不以652项测试或公开夹具代替所有自然用户效果证明。
