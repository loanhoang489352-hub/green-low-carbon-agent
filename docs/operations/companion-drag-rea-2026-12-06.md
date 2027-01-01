# 小绿拖动修复与Codex宠物REA静态核查

2026-12-06。设计见 ../design/companion-drag-rea-2026-12-06.md。前端skill已读。行为复现：完整页面新增测试在旧代码报layout CSS overrides gesture scale；visual-system.css展开态固定scale(.58)/bottom left覆盖脚本--pet-scale/top left；小屏另有display:none。独立宠物测试未覆盖页面级样式，这是之前漏检原因。用户所说不能自由拖动不等于所有pointer事件完全失效；实际证据为坐标/缩放合同冲突和小屏不可见。

## REA实际执行与证据

当日查阅https://github.com/morluto/rea的README及本机Codex 26.1120.6357.0应用资源。REA 7.0.0最初拒绝Node24.14.1；在npm隔离缓存使用Node24.22.1后CLI帮助可用，未改系统Node或agent配置。先只读ASAR清单定位webview/assets/async/268134.7ec32865a9.js（379238字符）包含petOverlay；标准库只读提取到私有.dev-run，不向产品复制代码/图像。

REA analyze-javascript-application最初直接ASAR因unpacked原生模块签名后哈希差异拒绝；按工具提示record-and-continue只读分析标记不可信，不改安装文件。随后分析阶段完成但因证据父目录未创建保存失败，并产生过大错误输出；不能称该次证据成功。创建目录后针对单个提取模块重新执行structure-only，退出0，规范证据保存成功：.dev-run/companion-drag-rea-20261206/evidence.json（36030字节），REA evidence_id ev_bdd33514066a49c3a06cbdf4e3de2655ecd56f288b1155fdc9186fa5cac8ac56；summary/progress/source.json/feature-index.json同目录。没有注入Codex进程、读取聊天或修改应用。

| 可见静态证据 | 本项目采用的交互原则 | 未证明部分 |
|---|---|---|
| petOverlay模块存在.no-drag控件排除、pointer capture与cancel/lost capture处理 | 角色拖动区与操作按钮分离，结束手势后抑制误点击，保留当前pointer清理 | 未运行Codex内部手势，不冒称其阈值与所有分支 |
| visibleBounds/workArea边界参数、stashedEdge状态 | 视窗内自由移动，按设备保存与缩放使用统一坐标 | 未实现原生桌面跨显示器、屏幕外收纳，也不猜其原生窗口层 |
| petOverlay.settings/hideMini与角色标签 | 形象定制与收起入口独立于拖动 | 不复制官方素材、私有代码或声称相同动画状态机 |

证据限制：REA为静态structure-only，覆盖不完整、动态表达式关系未决；静态存在不等于实际运行。单模块复制后分析与原包通过source SHA关联，不把整个Codex已完整还原当结论。关键词偏移见feature-index，工程为独立实现。未安装REA为持久MCP，npm缓存依赖仍保留便于复核。

## 实现与验证

四产品文件：visual-system.css统一为--pet-scale与top left；小屏显示紧凑宠物；pet-companion.css紧凑态隐藏定制/缩放柄避免夺取角色拖动区域、收起按钮保持；pet-companion.js新增角色聚焦后方向键16px移动，继续保留鼠标/触屏/滚轮/双指手势及本地保存；index缓存版本20261206.7。

完整页面tests/companion_drag_fullpage_20261206.cjs验证鼠标跨区移动、未误开定制、视窗边界、CSS/脚本scale一致、刷新坐标恢复、390/360可见/可移动、CDP真实触屏事件、键盘移动、滚轮缩放、四宽完整页面定制入口通过。原tests/pet_companion_ui.cjs的拖动/轮缩/柄/复位/边界/持久化/触控双指/设备隔离/减少动态通过。新增测试首次在旧代码失败，候选与官网结果待补。该能力仅网页视窗内，不是系统桌面任意位置。

发布候选848文件、四目标（JS/CSS/visual-system/index）、844非目标不变；脚本scripts/publish_companion_drag.py，阶段.dev-run/companion-drag-release-20261206/。最终发布与公网结果见后续补充。

## 候选门禁补充

冻结候选完整页面鼠标/触屏/键盘拖动、轮缩及坐标恢复通过；定制测试因紧凑态主动隐藏✎后旧夹具直接点隐藏按钮超时，补上展开步骤后再次通过；四屏宽更多菜单入口测试通过，预检通过。原批次PowerShell多命令最后exit0曾掩盖前一个Node失败，已逐项检查实际输出并补跑成功，不将该批次整体绿当证据。

REA规范证据仍包含明确资源限制：pet-module.js成员变更分析超过524288 alias states，因此只能当部分静态重建；不称所有语义关系已还原。提取模块SHA256=56060667485f3064d87ff72d60f08197b00cc2efb0c73f0423bc45f3e2f63a02。交互设计结论仅依据对应指针属性、排除选择器、边界/菜单字符串与项目实际验证，未作动态Codex运行归因。

## 最终发布与公网验收

受管发布published，新run 8cf380f4ef1a4b2cabf50e3c1723364d，18库逐库备份、844非目标保持、回退0。隧道重连一次后发布器公网就绪门禁通过。首次官网浏览器加载60秒超时、脚本下载20秒收到12288/24036字节后超时，未视为功能断言失败；带?v=20261206.7重跑官网完整页面测试通过：鼠标/触屏/键盘拖动、轮缩、scale一致、刷新恢复、小屏可见及四屏宽形象编辑入口。curl有界重试后pet-companion.js/css/visual-system.css逐字LF归一匹配工作区，ready200。

候选与回执 .dev-run/companion-drag-release-20261206/；仅本run/manifest仍当前且无在途任务时可python scripts/publish_companion_drag.py rollback，用户库不恢复旧副本。保留首次公网失败及REA工具失败过程。功能已部署和验证，网络一次成功不证明长期稳定；Codex内部完整状态机、跨显示器/系统桌面拖动未实现或证明。
