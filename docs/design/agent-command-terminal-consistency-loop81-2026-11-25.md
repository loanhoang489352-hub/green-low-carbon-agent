# 第81轮：命令终态回放一致性

日期2026-11-25；承接第80轮只读发现，关联A03幂等/持久Run与A11门禁。开始已读四入口，当前其他本项目会话idle，无并行维护；实际release为20261120-222250-7dff60，保留80的单文件取消修复。

## 依据与目标

当前commands.py的complete允许已封存done/partial/waiting_user被另一正常Run终态改写；_verified_result只检查Run正常终态，未校命令终态及owner_epoch。GET已拒绝状态冲突，但正常终态仍缺epoch一致性门禁。持久不一致可能源于遗留/异常数据，本轮尚无生产实际发生证明；必须合成真实SQLite复现，不能凭静态审查夸大影响。

同一已封存命令只能重放与其同owner_epoch、同终态、同结果摘要的Run。合法旧格式claimed+正常终态Run仍可有界补齐回执，不能重新执行业务。冷GET不修数据；POST与直接complete拒绝冲突，保留原行。空owner或不同owner不当合法，重启后两行同旧epoch仍应正常重放，无需等于当前进程epoch。

## 限定方案

仅commands.py增加纯匹配判断，供_verified_result、read_command_status正常终态及complete共用。claimed兼容；已封存必须状态相同且非空结果摘要，摘要内容沿原payload验证。complete在BEGIN IMMEDIATE后重新读取当前命令和Run（含owner_epoch），不依赖外层旧快照；已一致的封存只读返回，不重复写。仅claimed可更新，WHERE明确claimed并检查rowcount，版本/身份漂移固定CommandConflict。当前Run失败/取消/中断语义、归档标记、账号隔离、body冻结保持。无需schema迁移、生产数据清理或外部服务。

独立审阅补充：complete的摘要参数严格为64位小写hex。装饰器两处complete传入刚核验的不可变命令字段与Run终态快照，事务内再核user/command/token/request_hash/owner_epoch/run/conversation和Run终态，防归档验证后两行同时被改成另一组一致值仍发出旧正文；claimed被合法并发补齐成同终态/摘要允许幂等返回。直接旧complete两参数调用保持兼容但以事务内当前绑定为准，不冒其具有未提供的旧快照比较。

## 验证

正常三终态与旧claimed修复；不同终态六组合；owner不同/空、摘要错误/缺失、Run缺失/非正常；GET unavailable、POST conflict且无正文/业务重执行；已封存重复complete不写；真实事务锁等待后状态/epoch发生变化需重读拒绝；不同用户/会话保持隔离。合成归档使用实际STM/真实SQLite，正常/边界/异常皆保留旧源对照。候选源导入/SHA、固定测试集合及数据库/网络边界冻结，原命令回执/恢复/同库终态/公开payload/归档/取消相关回归。用户资料不外发，新模型地图天气0。

## 发布与回退

实际release冻结830文件，单目标+manifest，核829非目标及5保护。沿既有授权，发布前后本机/官网health/ready核验；17库私有逐库备份（非跨库原子）。当前server1允许一次应用重载与一次回退预算，prepare/apply时复查；同run/监督器/同名隧道及配置保持，身份或预算漂移拒绝动作。复用80已演练的有界发布工具，改本轮目标/证据绑定后重验工具。异常未知实例不强制回退，不绕审批。结束更新operations、PROJECT_MEMORY、A03/A11；完整11项与跨库恢复仍待。

## 2026-11-30接续：并行维护隔离

本轮131新增节点在旧源75失败/56通过，含于候选341全过；发布工具29全过，未改原10模块断言。当前仅完成本地prepare，未apply/备份生产库/重载。接续发现另一会话 `01a227fe-a2b1-7a30-8521-bd0102d1cfc6` 已从记忆说明扩展为旅行规划修复和当前服务恢复，状态active/waitingOnApproval；其实际公开基线与运行身份检查正在进行。本轮不启动重叠生产维护、不重复恢复。当前本地prepare回执只为当时磁盘STATE快照，不证明进程仍活着；11月29日的STATE时间不能当11月30日实时健康。

先完成本轮代码、证据与只读复核归档为已验证未部署；待该会话维护结束，重读其发布回执与actual release。若release/manifest/运行身份已变，保留本轮原冻结件，另生成重新绑定的候选/非目标清单与prepare，相关依赖改变则针对性重验；不能改旧SHA清单伪装新基线，也不能直接使用旧prepare覆盖其代码。用户既有单项发布授权继续有效，无需重复询问；当前约束是并行维护互斥而非缺少授权。源码更改已完整实现，整体11项不标完成。
