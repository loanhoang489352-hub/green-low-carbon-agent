# 行程站点顺序确认实施记录

2026-12-06。设计见 ../design/travel-stop-confirmation-order-2026-12-06.md。只读最近完成Run的消息和结构化站点，确定前站为assistant_proposal、后站经travel_place按钮成为user_confirmed。仅保留结构性结论；不保存原始对话、账号、出发地址或精确坐标。

根因：唯一地图结果只显示核验状态，无用户确认按钮；多候选才显示按钮；selected_point只检验当前候选证据，不检查前序用户意图。

实现：selection.first_pending_stop从逐日requested_places及places找最早未确认站；selected_point拒绝越过该站的后序选择。已明确指定user_constraint与user_confirmed不重复问；缺失前站也阻止推进。web/travel-map.js对唯一助手建议也提供确认入口，仅当前站有按钮；正文/地图明确候选预览及当前待确认位置，不撤销历史已确认后站。缓存版本20261206.4。后续地点与道路仍可作为预览，不冒称用户同意。

测试：新增2个后端测试验证前站未确认拒绝后站、确认后推进及历史后站已确认仍回到第一站。首次广组100项85过/15失败：部分旧夹具仍依赖给天数直出（上轮已改先问询）、一项直接选择第二站旧断言与本次新要求冲突，另有stage runtime binding错误；不把该组称全绿。将顺序断言改为先拒绝、第一站确认后才可选第二站；专门已有行程测试使用TRAVEL_INTAKE_AUTO=false隔离采集行为，91项通过，4个既有utcnow弃用警告；默认开启问询的test_travel_intake与新增顺序组46项通过。旧通用stage评估门禁未重建，不作为本次通过证据。

浏览器：基于实际页面和合成API，在现有地图切换/历史/XSS/账号隔离检查中加入唯一第一站按钮、提交place_index=1、首站确认后才提交place_index=2的断言，390/1280通过；冻结候选同测试通过。不是自然人或真实地图服务效果评估。

发布候选：848文件、四目标selection/handler/travel-map/index，844非目标不变；脚本scripts/publish_travel_stop_order.py。阶段与回执 .dev-run/travel-stop-order-20261206/。最终受管发布状态与公网结果见后续补充。

## 发布完成

published，新run b8de55b5bb0841bf96b2c87bdf039fb1；18库备份检查、844非目标不变、回退0。公网ready200。地图JS首次原始字节SHA不匹配，经逐字文本和换行核查：本地884个CRLF，服务响应0个CRLF，统一LF后SHA完全相同；因此新代码已服务，非缓存猜测。只在本发布仍当前、无在途任务时可python scripts/publish_travel_stop_order.py rollback，保留用户库。

局限：确认操作仍从地图卡发起；不把后续候选完全隐藏或停止全部地图查询，预览可继续浏览。首站无可用候选时需补充/更正地点后重查，不能确认空结果。旧历史任务中用户已确认第二站的事实保留；新版会提示并提供第一站确认入口。没有进行真实账号新写入或自然人效果评估。
