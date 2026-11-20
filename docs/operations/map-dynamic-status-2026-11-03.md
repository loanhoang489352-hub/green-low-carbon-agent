# 动态地图为何未启用：只读核对

2026-11-03 00:04（Asia/Shanghai），用户问“为什么我的地图不能是动态地图”。本次只调查，不修改地图代码、生产配置或重启服务，不调用地图/模型提供商，也不访问生产用户原始材料。

实际release 的 maps.py 与 travel-map.js 已读取。运行中的生产应用 `127.0.0.1:8001/api/map/config` 返回200、interactive=false、js_configured=true、static_map_available=true、code=MAP_JS_DISABLED；受保护 .env.prod 的 AMAP_JS_ENABLED=false，JS Key/安全码均存在。只记录布尔存在性和配置SHA，未输出凭据。当前直接原因是生产开关关闭，不是尚未写动态地图渲染代码。

10月31日[真实验收记录](agent-complete-repair-release-2026-10-31.md)记有SDK 10006 域名授权失败，之后保持关闭，发布了缩放/拖动后重新取得底图的交互预览。该替代能力已发布，不等于动态JS SDK已恢复。本次没有重新发送SDK请求，不能将旧10006称为刚实测的新错误。

本次检索的一手依据：[高德错误码说明](https://lbs.amap.com/api/webservice/guide/tools/info/)、[JS Key域名问题](https://lbs.amap.com/faq/js-api/map-js-api/create-project/46515)，检索日期2026-11-03。10006/INVALID_USER_DOMAIN指绑定域名无效，需核对控制台Key平台、greenagent.top域名授权及安全代理配置。不能只打开开关便声称修复，后续应明确实际SDK验收载荷/调用范围并正常审批，验证道路瓦片/交互后再受管启用；保留原域名/端口/隧道/网络限制。

同次公网 `/api/map/config` 的Python探针为HTTPError，未取得配置，未保存响应正文；没有新公网浏览器验证，不能将本机200当公网验收通过。结构性结果随本轮归档：[map-status.json](evidence/architecture-loop33/map-status.json)。本次只回答原因，动态SDK恢复仍未完成，第33轮候选验证独立继续。
