# 高德坐标解析与路线出口修复：已发布

日期：2026-10-29（Asia/Shanghai）。[先行设计](../design/amap-egress-repair-2026-10-29.md)。用户分别批准原34文件发布及追加地图4文件/配置；早先自动审批的范围阻断已由明确人工批准解除，本记录无待执行审批。

截图表示浏览器已返回坐标、报告约50米精度，后续地图解析失败。不能将浏览器坐标一概叫硬件GPS，也不能仅凭截图断定转换还是反查失败。真实服务探测中系统DNS返回198.18代理映射地址；对同一真实高德IP，保持SNI及证书验证，系统路径TLS等待超时，WLAN路径返回200/status1。此证据定位出口路径，尚未进一步区分代理规则、节点或源站出口限制。

新增`src/utils/amap_http.py`，仅显式启用时对固定高德REST域名选择物理接口、解析公开域名、验证TLS。DNS校验事务/问题/peer/CNAME归属/TTL，拒绝私网、保留及198.18地址；全请求截止时间、8MiB响应上限、无重定向。默认及其他域名保持旧urllib。仅接geolocate、TravelPlanningTool与静态地图三个入口。未发布工作区已有的第三方精确位置兜底，未更改系统DNS/路由/代理。

最终候选相关命令：`pytest tests/test_amap_egress_20261029.py tests/test_travel_experience_20261028.py tests/test_location_map_precision.py tests/test_bug1_amap_data_contract.py tests/test_bug15_gaode_staticmap.py tests/test_experience_chat_entry_20261028.py tests/test_travel_recovery_20261029.py`，**159通过、2跳过**，与主组合有重叠，不能相加。跳过分别为无测试密钥的可选真实API、沙箱内无服务的可选HTTP检查；另行真实探针及线上HTTP已实际通过。

发布清单在`.dev-run/deep-experience-20261029/network-candidate-sources.json`，四文件全部SHA匹配候选。新module SHA256为`ae7feb5b9befd97dc5cb80e293ce4bc1f774f07c3ea4f551458000f2a5a87671`。私密备份`network-release-backup/`保留原文件、manifest和.env.prod（绝不进入普通证据或版本库）。只追加`AMAP_INTERFACE_INDEX=17`，其他配置字节保留。发布记录`network-publish-record.json`，状态published_restarted_verified。

14:34起执行`python scripts/public_server.py restart-app --ready-timeout 55`，应用44152→5180，监督35368与该次隧道29400保留，固定URL保持`https://greenagent.top`，app restart count=2。未修改生产用户数据。

线上实测：本地、公网ready200；匿名POST `/api/location/resolve`使用公开地标合成坐标均200，GCJ02、城市/地址可用、error_code空、warning空、stored=false；静态地图均为image返回且no-store。已发布目录中的真实出行工具用公开两点查询公交成功3条。没有使用真实个人位置或生产账户。脱敏JSON见`evidence/deep-experience-20261029/`。

这证明本机当前地图链路恢复，不代表所有手机权限、移动网络切换或长期稳定性已验证。接口索引17仅适用于当前机器；更换网卡需重新核对。回退按私密备份恢复三个原文件、移除新增module/配置单行并恢复manifest，只重启应用；不恢复旧用户数据。
