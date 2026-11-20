# 技能市场修复与服务状态核验

日期2026-11-15，Asia/Shanghai。[设计](../design/skill-market-repair-2026-11-15.md)。本次用户撤回此前AGENTS.md附加指令，未修改AGENTS.md本身；留痕来自用户独立论文需求，修复与限定发布沿已有授权完成。

## 状态与真实问题

当前release是20261115-005155-d2e329，运行run b29b4a578e4742739bda8021b7673995；不能套用前一天旧release/旧PID。调查本机ready/health为200，正常审批后的官网ready/health亦200。首次沙盒公网套接字被拒是调查环境限制；最初误查/api/maps/config为404后按真实路由修正/api/map/config，interactive=true，不将错误路径当地图故障。

原普通目录浏览器测试可通过，不能将反馈泛化为所有点击均无效。新隔离Edge实际复现：重名卡片按name查首项会打开错误来源；长详情超过屏幕且没有内部滚动；键盘不可打开/Escape不关闭；tools字符串令详情抛TypeError；快速搜索新请求被loading阻断、旧结果覆盖当前输入。两个宽度的修前失败保留。另一个初始夹具permissions字符串会直接使整个网格渲染失败，保留但最终分项测试将其移至详情异常以分别验证。

## 实际修复

只改三个产品文件：catalog.py按技能名合并四源，管理记录优先且保留origins/版本；仅对本项目已核实的低碳出行、画像采集和挖掘运行名作下划线/包名别名处理，不模糊删除其他名称。筛选单来源仍可查看原来源。同名包文件、安装记录和SQLite均不删除/迁移。仅SKILL.md且没有入口的目录标为说明文档，不再显示安装。

skills.js按当前具体卡片索引取详情，不再find(name)；兼容异常数组字段，重复bind不重复挂事件；请求序号与token防止过期查询覆盖，详情有dialog语义、焦点圈定/返回、Enter/Space打开及Escape关闭。index.html给详情增加屏幕内滚动、固定可达操作区，脚本版本改20261115.1。

## 验证

隔离候选以当前release为基线，只有三目标，629个候选公开非目标字节保持；发布前完整manifest另外核对772个非目标。后端**27通过**（18旧+9新），0失败/跳过、1原pytest配置警告；合成SQLite43次、外网/库越界0。真实Edge1280/390各6项共**12通过**，同名来源、长说明、键盘/关闭、异常字段、查询竞态与无浏览器错误均通过。旧完整页面市场/滚动/卡片/错误文案与key恢复回归也通过，所用账户/API均为离线合成夹具。

保留过程：第一后端红测试2项因为测试父目录尚未创建而setup失败，创建后第二红为7真实失败/2通过；修后9通过，最终候选27通过。首UI运行只采集第一style块遗漏市场CSS，已修夹具为全部style块，未放宽视口/滚动断言；最终修前/修后都用相同完整CSS。旧页面测试在Escape新增有效关闭后仍再次点已移除遮罩而超时，保留失败并补明确Escape断言、重新打开后验证遮罩关闭。部署prepare初次GBK读manifest失败，显式UTF-8后通过，发生在生产变更之前。

## 发布

三个目标与manifest备份在.dev-run/skill-market-20261115/publication/backup，原配置、控制器、data-prod/8001/固定域名与命名隧道保持。前置27测试XML、12浏览器结果、旧页面回归、全manifest与目标SHA、真实run/三身份与重载预算均核验。正常审批下受管应用重载一次，应用17296→41756，监督器41388/隧道39224保持；server重载0→1，tunnel0，回退0。没有生产账号、真实模型/地图请求或数据库迁移。

本机和官网各六项核验：ready/health/map-config/新版skills.js/首页全部200，目录匿名401；脚本SHA均**8f01d32611c7ccfbdb73d67e4309ea50b5d0ad015828953ab40817ecef0eb027**，首页引用20261115.1，动态地图仍interactive=true。完整非目标772项保持。回退工具只恢复三个目标及原manifest并按真实预算受管加载，不整包回滚。

## 证据与边界

[结果与证据索引](evidence/skill-market-20261115/result.json)。原始合成测试/候选/备份及回退程序在.dev-run/skill-market-20261115；普通研究证据不含生产账号、密钥、对话或定位。线上鉴权目录未借用真实用户token强读；目录行为在真实候选隔离测试验证，官网验证资源/公开探活/匿名拒绝，分开报告。

技能可打开与去重切片已上线；安装执行权限体系、目录远程源可信性、全部11项架构质量验收不由这27/12项证明。前序节水storage独立补丁及Run集成记录继续，未关闭loop。

收尾只读/api/agent/capabilities显示agent/storage/retrieval/energy_rules/energy_storage ready，chat/energy ready，travel_tools unknown/travel ready=false，external_provider_checks=not_performed。本轮没有新外部工具探针，不将未知伪称全部就绪。当前state仍同run、监督器41388、应用41756、隧道39224，server1/tunnel0。
