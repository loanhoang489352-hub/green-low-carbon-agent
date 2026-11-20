# 出行计划 HTML 交付合同

景区补充（2026-11-16）：itinerary.destination_status、trip_scope、trip_date和schedule按用途展示；arrival_plan仅展示已取得的单程到达路线、明细及原推荐，不等同内部游览/返程。地点同名时使用当前任务版本的候选确认，不按距离自动选。新预览不发SDK或模型请求，包含当前位置的历史快照继续按原隐私合同省略，不以新定位补旧图。

生成器 `assets/report.js` 只展示：保留原推荐和顺序，不查询服务、不写画像、不修改Run/任务。宿主 `/travel-report.js` 精确映射此文件，Node脚本使用同源文件，避免模板漂移。

输入：`request_kind=route` 工具结果（兼容旧routes数组），或 `request_kind=itinerary`、itinerary.days，也接受完整响应的tool_result。点到点读取origin/destination/routes/recommended/weather；路线读取type/line/distance_km/duration_min/cost_yuan/carbon_*/steps/score_breakdown。多日读取days[].places/legs[].routes及已有状态。历史只消费已保存展示快照，定位省略提示继续保留。

报告：起终点/行程标题、原规划推荐、四指标、多方式比较、路线步骤、多日安排、天气、因子/分段公式/边界与待确认。推荐必须完整对象或唯一ID匹配；同方式不等于同路线。费用0与未知分开；范围不压成精确值；缺数据不算总减排。校验分段乘积/合计后才显示可复核算式，否则提示不一致。

默认只读iframe，sandbox无allow-scripts/allow-same-origin；展开同一报告，支持关闭/Escape，清空对话时移除。导出自包含HTML，只有固定样式+转义内容，CSP default-src none，无脚本/远程资源。来源链接去除凭据参数，预览不放行弹窗。不要把任意模型HTML放进同源可执行页面。

容量：报告先白名单投影、排除地图几何，投影上限1MiB，离线CLI原文件上限16MiB；路线20条、每日30地点/20路段、30天、步骤60条，超出明确缩略；无法生成保留原方案和地图并提示失败。报告不重新加载地图，“查看交互地图”和路线选择回到现有视图；未取得路线时保留失败/缺失，不用排版伪称规划已完成。v2展示所有备选的逐段安排、已知路段小计和未核实衔接；不把组合候选误称完整总价/总时长，不把未查询航空/其他高铁算作已覆盖。
