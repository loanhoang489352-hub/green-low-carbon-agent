# “连接中”占位不更新：启动顺序回归

2026-11-04，Asia/Shanghai。[先行设计](../design/connection-startup-order-2026-11-04.md)。用户截图触发定向修复，架构第41轮仍处于已设计/待实施检查点，不重叠启动。

确认根因：上次健康显示补丁引入let状态，但原页面更早仍调用checkConnection，访问处于暂时性死区的connectionCheckPromise，ReferenceError中断主inline脚本。先发出的知识统计仍能完成，符合截图RAG已加载而连接占位不动。没有i18n覆盖文字证据，也不能把本地工具WinError10013误判为用户网络故障。

完整实际inline脚本在合成DOM/存储/HTTP中执行，修前8/8均以明确ReferenceError失败；修后8/8通过，认证初始化、后续定位状态声明及末尾监听注册能继续，健康/失败/超时与原周期工作。原18连接分类合同断言未改，root与actual-release候选各18/18；共26种合同分别在两个源变体通过，不把重复运行算新增独立用例。不是浏览器布局/真实provider验收。

仅删除原提前调用及注释三行，保健康块初始化后的首次检查。root及release其他字节保持、反向还原精确匹配。当前本机/公网health均200/ok/health.status=ok；普通权限首次HTTP为WinError10013，正常新任务HTTP审批后成功，无重试旧被阻断的监听进程族检查。

已实现、已局部验证并完成本次限定静态发布。只转植actual-release单HTML，不发root整页dirty；备份HTML/manifest，核对663非目标和配置，沿用既有静态发布控制和严格HTTP全文核验。无需应用/监督器/隧道重启，不新增真实模型/地图请求，不改网络/域名/数据/端口。最终执行结果见下文。

## 发布结果（北京时间2026-11-04 23:28）

`publish.py check/backup/apply/verify` 全部完成。实际release仅删除三行，目标SHA `0fc82ca5c2a915e421e903324a198765be4db96c6941685c72318d50670cfa65`；HTML/manifest备份保留，D1路线补丁与其他663源/受保护配置保持。没有应用/监督器/隧道重启，原新run d61d1ded...身份与0/0计数核对保持，域名/端口/数据/命名网络不变。

本机与公网首页、health、ready六项首次请求均200；两份首页按原read_text换行转换及唯一既有CF analytics空脚本规则归一后全文匹配候选，health为ok/健康ok，ready=true。不是只查关键词或把服务端200当浏览器执行证明；浏览器执行顺序由新增全inline合成测试验证，没有真实浏览器布局验收。新页面刷新后执行新脚本，已打开页面不会自动替换内存中的旧脚本。

原18项仅测函数片段的覆盖遗漏已明确保留；新增8项修前全失败、修后root/候选全通过。上次“连接中”属于产品初始化回归，本轮不归因于用户操作、模型密钥或缓存。普通权限HTTP10013记录为工具限制；此新故障按正常审批完成HTTP、静态发布及核心受管身份检查。此前未执行的额外监听进程族动作未重试或换通道绕过，本轮正常审批没有拒绝。

0新增真实模型/地图、生产账号/聊天/定位或schema迁移。归档[完整证据](evidence/connection-startup-20261104/evidence-sha256.json)、[部署记录](evidence/connection-startup-20261104/publish-record.json)、[六项服务响应](evidence/connection-startup-20261104/deployment-probes.json)。11项架构未全部完成，automation ACTIVE。第41轮取消功能仍待实现；原before8不覆写，其中web三行的授权插队差异已保留effective-before及SHA，后续不得恢复旧快照重新引入本回归。
