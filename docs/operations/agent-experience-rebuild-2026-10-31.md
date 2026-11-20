# 出行与家庭节能：本轮诊断、修复候选及验收记录

日期：2026-10-31（Asia/Shanghai）。状态：**完整开发方案、对照诊断与首批本地修复完成；未部署。真实验收起初被自动审批拦截，随后经用户明确授权完成两轮：模型/换城状态通过，地点与路线覆盖未通过。**

方案入口：[专家设计、现状对照及分批修复](../design/agent-experience-rebuild-2026-10-31.md)。实际证据：[验收清单](evidence/agent-experience-20261031/acceptance.json)、[生产只读结构审计](evidence/agent-experience-20261031/baseline.json)、[本轮精确差异](evidence/agent-experience-20261031/candidate.diff)。

## 调查证据与结论

- 首先读取PROJECT_MEMORY及上下文修复、Jev协议、深入体验等既有设计/记录。当前实际release仍为`.public-run/releases/20261013-002655-93aa2b`，data-prod/8001。初始12个关键文件工作区与release SHA一致，不把Git相对旧提交的dirty状态当作全未发布。
- 只读SQLite `mode=ro`查看最近8会话的消息结构和dialogue_state；不归档原文、用户ID、会话ID、精确位置、画像正文或报告链接。最新13:25会话4消息：正文已换城，但request_state、itinerary.base_city、地图仍旧城；另一13:06会话3点2段全部取得。定位为状态patch/失效遗漏，不是每次高德查询都失败。
- 当前`/api/map/config`实际只读返回interactive=false、js_configured=true、static_map_available=true、MAP_JS_DISABLED；未输出密钥。10月13日记录曾启用SDK，今天有效状态不同；本轮没确定后来关闭的时间和原因，也没改生产开关。
- 几何解析同一segment把walking/bus/metro作为互斥分支、全部候选buslines串联；前端同时叠备选、单段选择时抹掉其他段。分别导致漏路、错误跨线与选择状态丢失。静态分支没有缩放。
- 画像确认字段确实进入家庭planner；Wiki在家庭主要进入最后解释，原行程ResponseContext未接Wiki；专用规划在通用ReAct之前返回。Jev当前主要Choice分流，可选家庭ranker默认off，不能以路由置信度证明计划质量。
- 已检索官方agent/workflow与eval资料、TypeSafe最新索引及Choice/Noul/Score、function_calling、sde_cascade、composite-scoring、smart-home和skill_suggestion；原.md访问失败后用无扩展名页面读取。官方示例/型号/成绩不作为本系统实测收益。来源与检索日期见设计。

## 实际变更

共7个应用文件，精确SHA见验收清单：

1. `src/agent/travel/state.py`：整城否定旧值+肯定新值更正，保持任务/天数/出发安排；换城时失效旧day_stops、day_suggestions、journey及旧日修改patch。假设/引用/第三方/不明确/单日更改不替换整城，同城更正不删证据。
2. `src/agent/tools/extended.py`：同段步行在乘车前保留；每个buslines候选列表只消费第一条，与走法一致；新增geometry_segments保留提供商边界，步行/骑行/驾车同样保留分段。兼容旧polyline，但新前端不跨分段缺口补直线。
3. `src/agent/travel/presentation.py`：历史快照允许geometry_segments，边界保持；未迁移或重写生产旧历史。
4. `web/travel-map.js`：普通路线只画选中方案；日程画每段各自选中的路线；每段方式按钮+一个面板，走法折叠，切日保留选择。静态影像与几何共享变换，可用按钮/滚轮缩放和放大后拖动；SDK可用时使用原有真实交互并隐藏静态预览控件；旧图片回调不能覆盖新图状态。
5. `web/index.html`：新资源版本`20261031.1`，隐藏面板/44px按钮样式；去掉普通事件及小于1秒步骤的琐碎耗时文字、图标串，保留真实秒级耗时与总耗时；支持partial状态；去掉点对点切方案的100ms异步重画窗口。
6. `src/agent/core.py`：行程使用本轮已取的Wiki上下文；新增真实日程候选LLM span、地图工具span与覆盖数/失败状态、简明任务执行计划。家庭把画像合并与行动筛选/计算分开记录，说明实际优先级和执行器；没有增加伪造思考或延时，没有改模型预算/参数。
7. `src/agent/routing/router.py`：采用Jev时主界面说明其只负责分流；原置信度诊断数据保留，不以100%字样当方案质量保证。协议、阈值、模型和开关未改。

新增15项Python回归及一套实际Edge UI测试；增强两套既有UI回归的新版方案/缩放合同。其余既有dirty实现、因子配置、模型与检索参数保持。本轮没有实现完整observe-revise控制器、家庭Wiki驱动的候选诊断、Jev Noul/Score或真实测量反馈；这些是设计中后续工作包。

## 验证过程与真实结果

1. 初始新反例13项=4失败9通过：缺少整城更正或旧证据未失效；修复后状态相关69项通过，之后加入工具/上下文/trace集成回归，共15项新增用例通过。数据全部为公共合成场景。
2. 工作区17模块联合341项=**339通过、1失败、1跳过**。失败是`test_travel_truthfulness.py::test_every_route_geometry_comes_from_its_provider`，期望2018因子上界0.648而工作区既有新因子返回0.5177。用修改前extended.py在相同工作区配置下单独复现相同失败，原失败XML保留，未修改断言或原因子制造全绿。
3. 从实际release复制src/web/config/plugins/knowledge_base，叠加仅本轮7文件，测试使用工作区相关测试，构建独立候选。保持原生产carbon_factors配置；同17模块341项=**340通过、1跳过、0失败**。跳过的是无GAODE_API_KEY情况下默认不运行的真实高德API用例，不能算通过。Python3.14/Pydantic兼容性及utcnow弃用警告保留。
4. 实际Edge新UI套件通过：320/390/1280宽度、每段一个可见方案、长走法折叠、同日多段选择保留、切日保留选择、快速12次切换、分段不补直线、底图/几何共同缩放拖动、复位、普通路线只显示所选方案、无页面横向溢出/JS错误。全部外网被拦，底图/API合成，不是实地导航验证。
5. 实际Edge既有历史套件通过：390/1280、点位地图、几何、按日切换/键盘、未知费用、历史碳边界、XSS、快照历史、旧历史提示、旧普通路线、换号迟到保护及刷新新会话。
6. 实际Edge SDK夹具5组通过：底图先显示、加载期间最后选择生效、只显示所选、原实例复用、放大按钮与重复complete不回拉、主动静态回退、禁用SDK不下载、暂时配置失败可重试、地图error与10秒初始化超时释放并保留静态图。SDK是合成实现，不能当真实供应商SDK认证。
7. UI截图已目视核查；发现多段选择后第二段颜色仍像备选，修正所有已选分段高亮、数量文案（区分几何段数与方案数）及缩放按钮顺序后重跑新UI和SDK套件通过。记录最后版本，旧超高card截图的滚动裁切不作交付图。

主要命令（均从项目根执行；候选pytest在candidate目录执行同模块列表）：

```powershell
python .dev-run/agent-experience-20261031/audit.py
python -m pytest tests/test_agent_experience_20261031.py -q -p no:cacheprovider --basetemp .dev-run/agent-experience-20261031/pytest-new --junitxml=.dev-run/agent-experience-20261031/new.xml
python .dev-run/agent-experience-20261031/baseline_check.py
python .dev-run/agent-experience-20261031/build_candidate.py
$env:NODE_PATH='C:/Users/25034/node_modules'
node tests/agent_experience_ui_20261031.cjs
node tests/travel_map_ui.cjs
$env:ITINERARY_UI_OUTPUT='D:/green-agent/.dev-run/agent-experience-20261031/history-ui'
node tests/itinerary_map_ui_20261029.cjs
python .dev-run/agent-experience-20261031/archive.py
```

联合pytest模块：test_agent_experience_20261031、test_context_state_entry_20261031、test_itinerary_followup_20261029、test_itinerary_map_entry_20261029、test_itinerary_journey_20261029、test_itinerary_review_regressions_20261029、test_bug1_amap_data_contract、test_trace_profile_jev、test_chat_context_trace、test_energy_fast_response、test_travel_truthfulness、test_jev_energy_ranking、test_profile_energy_experience_20261028、test_energy_personalization、test_energy_no_hallucination、test_wiki_retrieval_store_integration、test_wiki_retrieval。实际命令见对应XML模块记录；不与前面子集69/153/15或旧工作数相加。

## 自动审批拦截与待办

普通sandbox启动Edge最初因进程/管道权限失败；在批准的隔离浏览器进程权限下三套UI完成。只读本地map config最初被sandbox socket 10013阻断，按只读权限重试后取得上述状态。

两轮真实服务合成验收脚本`live_check.py`已经写好：DeepSeek使用现有key，仅合成隔离账号与公共杭州→苏州一日游，AMap公共景点/路线，输出仅结构性验收。**自动审批拒绝了执行**：理由是读取生产凭据并向DeepSeek/高德外发载荷，当前授权不足以证明用户允许这些具体目的地/内容，隔离声明本身不够。脚本未启动，没有通过替代命令绕过；已用异步问题请求限定授权，等待用户选择。该脚本是待执行验收方案，不能将其存在视为已发过真实调用。

仍需：限定授权后的真实模型/地图合成验收；真实SDK固定域名验收并决定是否恢复AMAP_JS_ENABLED；用户审阅完整开发方案后的第二批领域闭环实施与Jev对照实验。没有真实用户效果、真机iOS/微信、独立领域专家验收或实测节能数据。

## 部署与回退

**本轮未部署、未重启应用或隧道、未改生产开关/配置/数据库。**7文件release SHA仍等于修改前；其他既有工作不撤销。工作区before备份在`.dev-run/agent-experience-20261031/before`；其中router/presentation因首次备份列表遗漏，按本轮唯一字符串改动反向重建并与release逐字匹配后补存，其他5项为改前直接备份。精确candidate.diff与SHA归档。

如需回退候选，只恢复本轮7项及对应UI测试修改，不整仓reset、不删除他人dirty内容、不回滚生产新消息。后续发布沿设计限定候选清单/manifest备份与受管应用重启；正式上线记录必须单独追加，不能因候选测试通过标记已部署。

## 16:29 两轮真实合成验收结果（用户授权后补充）

用户明确回复“允许这两轮合成验收”。先补设计授权范围，再重提同一个限定脚本执行权限，获准执行；既有拒绝保留为历史记录，没有绕过拒绝。

命令：`python .dev-run/agent-experience-20261031/live_check.py`，真实DeepSeek deepseek-chat和高德公共地点，隔离synthetic-a账号/SQLite/Wiki配置，关闭Jev与额外框架请求，没有生产用户画像/原文载荷。脚本退出1，完整结构性结果见[live-result.json](evidence/agent-experience-20261031/live-result.json)。

- DeepSeek实际2次成功，均有request_id，耗时4391.33ms/3881.03ms（仅模型调用，不是端到端时延）。
- 杭州→苏州两轮保持同一task_id；每轮request_state.city、itinerary.base_city、地图各天city均符合当前城市。本轮换城修复在真实模型参与下成立。
- 每轮2个候选地点、2次高德请求；杭州2项unmatched，苏州1项unmatched/1项ambiguous，均0核验点/0已查询交通段。map工具步骤真实结束为error，原脚本要求done/partial，故对应检查false；这不是未执行，而是查询匹配未产出可交付地图。
- **整体passed=false，不能称真实地图/路线验收通过。**unmatched/ambiguous来自提供商返回后的匹配分支，不能归为已证实网络断开。具体各项unmatched是别名、分馆或城市字段何种原因，未保存原始候选响应，证据不足；没有改宽地点匹配来伪造成功。
- 已按两轮上限停止，不追加模型/地图调用，不因失败自动重跑。仅在隔离已保存历史中读取公共合成unresolved状态用于诊断。尝试只读本地接口17状态的CIM查询被sandbox拒绝，未取得接口状态；没有改系统出口配置，也不以该失败推断高德网络故障。

下一步需要完善候选地点消歧/用户确认和观察后修订的衔接，再做对应隔离回归及限定真实验收；这与设计第二批闭环工作一致。本轮只补真实验收与失败诊断，不扩展到家庭/Jev或部署。线上7文件仍未更改。
