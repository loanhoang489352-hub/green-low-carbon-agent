# 绿色出行 HTML 计划与技能交付优化

2026-11-15。用户要求核实实际 skill 调用、完善粗糙的方案呈现、HTML 报告与预览，按既有授权实施和限定发布，所有过程为论文留痕。

## 现状与依赖

实际 release `20261115-005155-d2e329`：core 普通出行早返进入 `run_domain(RouteHandler)`，调用既有 travel_planning 工具；多日进入 ItineraryHandler；ReAct 才可选择 LowCarbonTravelSkill。不能因市场有 SKILL.md 就声称每次出行走 skill。现有 Skill v2.0 的宿主适配调用真实路线工具，但本地包说明 v1.0 内容只有关键词、工具、边界；没有报告构建/交付合同。web/index 的 addMessage 只提供聊天正文、路线对比、地图，HTML 围栏按代码显示，普通规划没有 HTML 报告预览。已有家庭报告路径是持链接可读，不适合把精确浏览器定位另持久化成公开出行报告。

保留 task_envelopes、Jev已批准路由、候选确认、行程续接、预算取消、因子公式与排序、地图初始化中转。工具/MCP选择依据任务：复用当前真实地图、天气、碳计算工具，不为排版新增外部模型/地图/MCP调用；使用实际 Edge/Playwright 验证 iframe 和完整页面，标准技能资料与MDN在线核验。不向新服务发送生产资料。真实模型/地图/路线请求预算为0。

## 实施合同

1. 技能包将交付分为条件核对→既有路线工具→证据检查→结构化结果→确定性HTML报告。实际共享呈现器放 `skills/low-carbon-travel/assets/report.js`，UMD同时供浏览器和Node；`scripts/build_report.cjs input.json output.html` 真正离线生成同源 HTML，不依赖LLM自由拼HTML。SKILL.md链接查询/缺失/交付边界，说明正常领域路径与技能适配差别，不把脚本误称新规划服务。
2. 静态路由精确提供 `/travel-report.js`，页面在 addMessage 得到 route/itinerary 结构化结果时挂载报告。当前和手动历史的同一快照走同一渲染器；历史定位已省略时继续提示，不回查定位或补查询。无数据/失败报告仍明确缺条件，不生成成功路线。
3. 报告包含页眉、起终点/行程概览、已给定推荐及理由、时间/费用/距离/碳排关键指标、多方式对比、选定路线的分段步骤、多日安排/覆盖度、天气与适用性、可复算因子/公式/来源及待确认事项。推荐以现有完整对象或唯一匹配确定，不按type误将多条同方式都推荐；不自行排序。未知数值不补0，0与null区分，范围不当精确值，异边界不计算减排百分比。
4. 默认直接嵌入报告预览，工具条可放大到带可关闭/Escape/键盘焦点管理的对话框，下载自包含HTML。报告内无脚本、远程图片/字体/SDK，不额外初始化地图；交互地图仍在现有消息内，提供定位到该地图的按钮。路线步骤是已有数据，缺失说明未取得；不伪造具体出发时刻、时刻表、预订链接或POI开放状态。
5. 报告在 `iframe sandbox=""` 的 srcdoc 内展示，转义全部动态文本，限制数据大小/数组显示并显式提示截断；CSP禁所有外部请求及脚本，允许内联样式；源URL仅HTTPS/HTTP且移除凭据查询，外链不在预览中跳转。离线下载只有固定模板/转义文本和受限链接；不执行模型返回任意HTML，不把聊天代码块当可信可执行页面。每份报告不写localStorage、不上传、不落生产报告库；下载由用户点击。

## 验收与发布

测试正常：路线推荐/对比/步骤/碳明细、多日/历史、CLI导出、完整页面自动预览/展开/下载/返回地图；桌面和390px浏览器截图人工核看。边界：0/null/范围/同方式多路线/缺推荐/空结果/部分多日/无几何/旧历史、长文本和大数组。异常：恶意HTML/JS URL/带key URL、错误数字/格式/循环对象、未知报告数据、下载或预览失败可关闭、重复挂载和账号切换清理。只读静态路由及资产候选必须实际HTTP验证，避免再次404；相关旧地图/行程/碳排/技能测试回归。失败过程保留，冻结候选按实际release构建，只发布明确目标、SHA、manifest及私有备份/限定回退；后端白名单需要一次受管reload，保留一次回退余量，不整包上线。

参考：https://agentskills.io/specification ，https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/iframe ，https://developer.mozilla.org/en-US/docs/Web/API/HTMLIFrameElement/srcdoc 。结构规范和沙箱只是实施依据，不能替代功能/效果验收。完成后写operations、PROJECT_MEMORY及11项台账，技术验收不包装成自然人行为收益。

冻结接续：包有兼容 skill.json 且市场优先读取该版本，因此同步其适配包版本为1.1.0和报告描述、可移植适配版本1.1.0，宿主运行技能2.0.0保持；候选从七目标补为九目标，必须重新校验冻结测试和SHA。旧10月行程入口测试在候选出现4项RunJournalUnavailable，先用未修改release独立复跑同样4项，记录为既有旧夹具/协议不兼容，不计入本批通过数或通过修改产品回避。报告本身的多日、历史与失败实际浏览器另验。

发布接续：首轮受管restart_app已因HTTP就绪返回，但监督器状态写盘仍短暂starting，紧接要求status=running误判而恢复九个磁盘目标。随后同run/server2/tunnel0已running，且GET `/travel-report.js`实际返回新路由的 `UI asset unavailable`（资源已回退删除），证明新白名单已在进程中加载。后续不再重载，先核对该新路由及原文件SHA，再重新放入已冻结九源和manifest并实际HTTP核验；失败只恢复同九源/manifest。保留首轮失败，不更改受管计数或规避其上限。未来发布器应等待状态稳定后才判断失败。
