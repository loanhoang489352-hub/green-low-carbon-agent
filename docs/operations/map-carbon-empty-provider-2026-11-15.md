# 地图底图与公交碳排专项修复

日期：2026-11-15；[先行设计](../design/map-carbon-empty-provider-2026-11-15.md)。用户授权修复发布并同意本次限定高德验收。所有测试使用合成输入；仅对本人最近结果做字段投影排查，不外发、不归档私密原文或精确坐标。

## 原因与实施

1. 截图不是整个地图组件缺失：SDK标志、A/B和路线已经绘制，道路底图未取得。一次真实SDK在5/15/35秒均复现灰网格；SDK脚本、插件、图标200，而jsapi.amap.com/web/init请求超时。此时旧Map.complete仍触发并错误提示可用，不能把complete等同于底图视觉验收。夹具的静态图调用被主动拦截，其ERR_FAILED不是生产静态图故障证据。
2. 公交碳排为null的真实结果同时出现“含铁路”及空铁路步骤，而自驾已有情景值。递归空占位对象被当真实railway/taxi；碳排随后正确拒绝混入未知方式，但上游误判使正常公交也不能算。现在归一化及碳排解析共用递归空活动识别，保留非空未知/异常/真实铁路的拒绝估算边界；不杜撰铁路里程、不将未知变0。
3. SDK道路TileLayer.complete作为底图加载门禁，超时保留路线示意及原因；增加“重新加载底图”，销毁异常实例、保留选中路线，旧回调不得复活。旧SDK适配保留Map.complete兼容。没有切SDK版本、密钥、DNS或网络配置；该工程修复不等于外部高德连通性恢复。
4. 情景元数据和前端区分CO2/CO2e，沿用现有注册因子、版本、来源、公式和边界，未改变因子值/检索/模型/排名参数。公式按各分段里程×适用因子求和；知识库提供依据，确定性计算模块执行。真实缺少活动数据仍待补充，历史回答不篡改，不登记实际/核证减排。

## 验证与局限

修前14项首次有测试方法拼写错误，修正夹具后真实5失败/9通过，保留carbon-red.log。修后92项相关通过；以实际release775项冻结后仅覆四源，候选145项通过、显式排除1项真实路线测试，不计跳过为通过；6条旧配置/弃用警告。新增14项包含于145项，不重复相加。8项新Edge地图/单位合同、5项旧地图交互、8项配置重试、7项key归属同步回归通过。首次浏览器夹具缺charset及MockMap覆盖内建Map已修正，不算产品缺陷；首次候选copy未完成即测试无tests，随后完整冻结重验通过。

真实服务预算独立：用户批准1次SDK、最多60资源，本次10资源尝试、7实际联网，模型0、路线规划0；本次视觉失败如实留存，不能复用为第二次SDK授权或认定已恢复。官方依据：[生命周期](https://developer.amap.com/api/maps-javascript-api/guide/map/lifecycle)、[TileLayer](https://developer.amap.com/api/maps-javascript-api/reference/layer/tilelayer)、[路线字段](https://lbs.amap.com/api/webservice/guide/api/direction)。

## 发布记录

已准备四目标文件及manifest备份、所有771非目标SHA及配置保护、回退；本轮旧run应用重载3/3，故不再调用restart-app。沿用已有完整修复发布授权及正常审批执行一次受管stop/start维护；17个SQLite库停写后逐库私有一致备份quick_check=ok，不声称跨库原子快照，不将备份/密钥入研究附件。发布完成状态、实际run/目标SHA和官网验证见本节后续及脱敏证据。

最终：四文件已限定部署，本机与官网ready/health/map-config/新脚本/首页共10项200，interactive=true，页面新版本20261115.4与CO2e修复可见。新run为69c273cda08d4a938efd4ddd1b123bd4，重启计数server0/tunnel0；771非目标和配置保护保持。管理员原密钥两表仍各一行、均可解密，未发模型请求。

首次核验原Python User-Agent官网403，改用浏览器及验收User-Agent就绪200，再完整10项核验通过；未修改WAF/网络。第一次脚本原始SHA不等，是旧travel_map_js处理器read_text规范化CRLF造成；按实际响应LF文本核对通过，磁盘SHA未变。不把两种探针差异隐去或当生产产品缺陷。

磁盘目标SHA：carbon.py f40c748b008b6bd7263d6e6050ea1647b249246c5d9af64fc0185d360ae96bd4；extended.py 0914c6208da0a1d135160c1f780b1c429746143e1b3a55457a08fd8107675d18；travel-map.js 8d5cdeccede2d229454e34dc0c5e15edf199db2da63acd8fbe4e5aac118acaba；index.html 2a8079b9968860ed596454899902ad5d92d1b806823ec327b844959211af6539。HTTP地图脚本LF规范SHA为bd757b148906122a1f4c1cbec5241a46950f184060c230e252c72a84617e5816。

状态：已设计、已实现、候选已验证、四目标已部署；**外部底图视觉恢复仍未通过**，本轮只修正就绪误报、真实重载及公交空活动计算。新门禁未再调用真实SDK，未声称供应商连通性已恢复。[脱敏证据](evidence/map-carbon-20261115/result.json)。A05/A11及完整11项未整体完成，自动心跳不关闭。
