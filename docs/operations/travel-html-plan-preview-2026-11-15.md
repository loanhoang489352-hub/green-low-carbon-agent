# 绿色出行 HTML 报告、预览与技能交付

日期2026-11-15。[先行设计](../design/travel-html-plan-preview-2026-11-15.md)。本专项已设计、已实现、已验证、已限定部署，不表示完整11项全部完成。

## 实际调用与问题

核查实际发布源：普通出行在 core 的 TRAVEL_PLANNING 早返走统一 `RouteHandler → travel_planning`；多日走 ItineraryHandler；ReAct路径可选择宿主 LowCarbonTravelSkill。这三条不是同一调用链，不能仅因市场出现SKILL.md便称每轮执行Skill.execute。现有可安装适配包主要是关键词/工具/边界，网页只是聊天文字与路线卡片，普通出行没有独立HTML报告预览。

本轮把确定性报告构建实际放入技能包并接网页交付链，没有为了展示重复地图规划或改变领域控制：`skills/low-carbon-travel/assets/report.js` 同时供Node脚本和浏览器使用，网页 `/travel-report.js` 精确指向它，addMessage处理当前结果和手动恢复的历史结果时自动挂载。包SKILL.md/skill.json及可移植适配版本同步1.1.0，宿主内置运行技能2.0.0保持；新增真实 `scripts/build_report.cjs` 和报告合同，修复预检只看旧distance、不检查实际distance_km的缺口。

## 交付行为

- 聊天结果直接显示“你的低碳出行计划”HTML预览，可“展开阅读”“下载 HTML”“查看交互地图”；展开支持关闭/Escape/返回焦点，清空会话时移除打开的报告。
- 报告包括起终点、原推荐、时间/费用/距离/排放、多方式对比、推荐分段步骤、天气与出发核对、碳排分段计算/版本/边界/来源/待复核、缺失条件。多日报告包括真实地点名映射、逐日与分段方式、候选/未加载路段，避免内部ID或不完整覆盖伪装完整行程。
- 保留既有排序，不按type误匹配多条同方式；唯一ID或完整结果匹配才标原推荐。0与null分开，范围保留范围，异常或乘积/合计不一致不假装可复算；缺因子/路线不造值，不跨边界算减排比例。没有新增出发时刻/班次/费用猜测。
- iframe sandbox为空，报告无脚本/远程资源，CSP禁网络和执行，全部业务文本转义、来源链接去凭据；不执行任意模型HTML。下载为自包含HTML、可离线读；报告不另开SDK，按钮回到原地图。报告只在本轮浏览器内存生成，不写生产报告库/localStorage，不保存精确定位到公开链接。

## 验收证据与局限

冻结候选以实际release构建，最终 **105后端/技能检查通过**，含真实静态白名单与共享文件映射、缺文件、实际字段/异常数值、标准包/manifest兼容、既有碳排与空活动计算。**19项报告合同**覆盖正常/0/null/范围/推荐歧义/分段核算/恶意字符串/URL凭据/输入大小/循环对象/多日缺失/离线CLI与不覆盖文件。**20项实际Edge桌面1280/手机390检查**覆盖完整页面自动预览、展开/关闭/焦点、下载后file离线打开、原地图入口、历史/重复挂载、多日地名/缺失、失败路线、下载异常、XSS不执行不联网、清空移除。原地图5、碳明细6以及既有行程界面回归通过；组间重叠不作为独立样本相加。

浏览器首轮7项后失败：测试context把localStorage初始化脚本注入所有子框架，并人为禁用Worker，导致在沙箱iframe出现访问异常。修正仅顶层初始化、测试页面不调用Worker；产品iframe没有放宽sandbox。原7项部分结果保留，最终双宽度20项无pageerror/外域请求。

首轮冻结旧行程入口4项RunJournalUnavailable，105项中的其他检查不受此失败排除影响；在未修改release副本独立重跑相同四项仍失败。完整旧文件基线4失败/1通过，本批候选初轮4失败/105通过；旧失败的根因未在本专项作产品修复，不声称这些入口已通过。最终105项为明确选择的正常集合（包括新增版本一致性检查），失败用例及XML保留。多日/失败/历史报告已有独立真实浏览器验收，但不替代整个旅行系统质量验收。1项既有asyncio_mode配置警告保留。

## 发布、回退及官网核验

实际release `20261115-005155-d2e329`，九目标：system.py、index.html、低碳包SKILL.md/skill.json/skill.py、check_result.py/build_report.cjs、assets/report.js和references/report-contract.md。冻结SHA、原文件与manifest私有备份、受管应用重载及限定回退已准备；789非目标与五项配置保护SHA保持，不整包上线。

首轮受管restart_app在HTTP ready后返回，监督器status写盘仍短暂starting，发布器紧接要求running误判，自动恢复九个磁盘目标。该逻辑错误已向用户说明，未冒发布成功。随后同run/server2/tunnel0运行正常，GET新资源返回新白名单分支的 `UI asset unavailable`，证明新路由已在进程中加载、仅资源回退。按先行补记核对路由、原文件和候选SHA后重新放入九目标+manifest，不再重启或改动受管计数；新资源200且原始SHA相同。发布器补状态稳定等待，首次失败结果单独留存。

最终 run `9454885bb34146fab20c4219e644b372`，应用22092，监督器38116、隧道36988，server2/tunnel0，running/local_ready=true。保留 greenagent.top、data-prod、8001、命名隧道、网络/凭据。

官网隔离Edge实际页面验证：health/ready/新JS/首页均200，ready=true、脚本SHA/HTML新引用一致；实际官网页面注入公共合成结果后直接生成预览、展开阅读并可关闭，截图已保存。拦截全部业务API和外域，不读取生产账号/对话，真实模型/路线/SDK调用0，没有复用旧地图额度。此为软件与合成内容验收，不是自然人体验收益或真实provider规划质量实验。

## 可复核产物

[脱敏证据目录](evidence/travel-report-20261115/) 包含冻结结果、基线失败、合同、双宽度截图、公开合成HTML、发布九目标SHA及官网结果。[打开合成示例HTML](evidence/travel-report-20261115/sample-plan.html)。下载示例中的路线、时间、天气与因子是明确标注的合成夹具，不作为真实出行建议或论文实际效果。已请求Codex伴随浏览器打开本地示例，工具返回queued，不把排队视为用户已看到；聊天另附可打开HTML/截图。

后续：完整执行架构A01–A11、真实服务质量、行为理论校准/自然人实验和因子原始版本复核继续。HTML预览不会把缺失数据变为完整计划，当前不渲染任意模型代码块为可执行页面。参考[MDN iframe](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/iframe)及[标准技能结构](https://agentskills.io/specification)。
