# 地图重试修复与服务再次离线

2026-11-14接续，依据[设计](../design/agent-recovery-map-followup-2026-11-14.md)及[原地图设计](../design/agent-service-followup-2026-11-11.md)。

已实现web/travel-map.js手动重新检查负缓存、未启用/未配置/临时故障说明。显式点击重新读取配置，并发卡片共享加载，迟到结果受容器连接状态及版本保护。候选SHA为b62b22b30c136d996a1ec1b2eb412cf638ba1ed65eda053f19ab9e458a011da6。旧线上SHA为3b8c0da57dd388861bdd063c4886eb10282377114eadba2bba0183476d806036。

## 实际测试

PowerShell设置NODE_PATH为C:/Users/25034/node_modules后执行以下命令。Edge使用独立临时profile，全部HTTP路由响应合成夹具或拒绝外连。

```powershell
node tests/travel_map_config_retry_ui_20261111.cjs web/travel-map.js .dev-run/service-followup-20261111/map-retry-final.json
node tests/travel_map_ui.cjs
$env:ITINERARY_UI_OUTPUT='D:/green-agent/.dev-run/service-followup-20261111/itinerary11-14'
node tests/itinerary_map_ui_20261029.cjs
```

新增8/8、旧交互5/5、分段地图390/1280两宽度11类检查通过。涵盖关闭后恢复、持续关闭零SDK、缺Key后恢复、并发两卡、503再次重试、卡片移除、等待中换路线、底图错误保留原因。旧回归含缩放/超时/SDK异常和历史兼容。

11月11日修前实际release运行新增8项全部失败。初修后5过3失败，源自测试SDK全局Map覆盖原生Map，11月14日更名MockMap后8全过。保留before/after/final三份结果，未放宽断言。最初沙盒Edge启动失败，正常受审提升后执行成功。测试结果限离线前端行为，真实SDK尚待验收。

## 发布与故障

仅完成候选与备份，尚未上线。`.dev-run/map-static-20261114/record.json`记录候选、测试、旧新manifest SHA和5段差异。旧manifest SHA为020682c80f6732277cef240fccf26a52b0b4dffaf6a6176e3afe23bf4581a4f9，2目标/666非目标/5配置控制保护匹配第47轮。地图服务开启与控制台上下文仍待。

发布前发现受管run已于11月12日01:29:36+08停止，应用4次、隧道20次重启计数，固定错误App failed repeatedly。11月14日只读检查8001/20249无监听，本机ready curl7连接拒绝，公网ready HTTP530。运行状态已替代11月11日恢复快照。仅提取日志异常类计数和固定标记，末2MB有170个APIConnectionError，未取得准确退出原因。没有将连接错误直接当成应用退出根因。

本轮生产start/stop/restart/prepare与发布均0次，真实模型/地图验收调用0。此前一次恢复授权已执行，R3具体方案待用户同意。收到授权后按设计核验身份/备份、一次受管恢复、验证，再推进限定静态发布。A05地图体验局部验证完成，A11可用性出现新故障，A01–A11整体仍未完成，automation保持原状态。

## 用户授权后的恢复与正式发布

用户2026-11-14明确“授权所有操作”，并重申为硕士论文保存操作记录。已更新PROJECT_MEMORY长期规则。先前待批与未发布段落为此前状态，本节为最终实际结果。

首次预检因旧PID存在停止，未调用start。只读CIM确认隧道旧PID5580被LenovoUtilityService.exe复用，创建时间晚于旧run，旧监督器/应用PID消失。修订为核对进程身份后，备份state/public-url并验证第47轮保护SHA及legacy协议。12:39:07北京时间一次受管start，新run 5707cac9e3944c3aa1cc5da20dc9c788。初次公网530，隧道connecting，保留原结果。12:40:34本机与公网四端点全部200，三身份与8001/20249归属一致、edge_ready=true。

12:41:16完成单JS+manifest静态发布核验，官网与本机脚本换行归一SHA均为b660608a0fdd0d2adc2701cc29c41e7b7e7d55da712a64331309d9d96cf8e823，与候选一致。原文件字节SHA为b62b22b30c136d996a1ec1b2eb412cf638ba1ed65eda053f19ab9e458a011da6。667其他release文件和5配置/控制器SHA保持，监督器37336/应用30500/隧道21136身份保持，应用与隧道重启计数均0，发布额外重启0。备份及rollback入口留在.dev-run/map-static-20261114，目标及manifest原SHA匹配才回退。

执行recover_once.py、probe.py recovery-probe.json、publish.py apply、probe.py published-probe.json，均使用项目.venv解释器和正常自动审批。生产模型/地图验收请求0。当前交互地图配置仍MAP_JS_DISABLED，真实SDK仍待配置核对与验收。原应用退出准确根因尚未确定，网站恢复不代表长期稳定性验收完成。已设计、实现、离线验证、限定部署的范围为地图状态与重试入口。A01–A11整体验收继续。
