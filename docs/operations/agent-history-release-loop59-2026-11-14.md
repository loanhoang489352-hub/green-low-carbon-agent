# 第59轮：长历史归档与输入读取已限定上线

2026-11-14，设计见[第59轮方案](../design/agent-history-release-loop59-2026-11-14.md)。用户明确继续达到全部完成条件；本轮只完成A03/A04中的可独立发布切片，不将完整11项标完成。

## 实现、验证及发布

以当前实际release为基线，只移植此前历史保留两源和第53轮TTL事务修复。core只改chat/_recent_conversation_history；STM七原方法、cleanup_expired及两新增归档方法，必要导入和16MiB常量。229其他Python源码保持当前线上字节，包含最新health/executor修复；根目录累计Run协议没有混发。

隔离候选测试81通过、3明确取消选择：两个root-only命令回执、一个未部署完整历史显示API。源路径前后锁定candidate/src，283次合成SQLite连接、外网0/生产库越界0。覆盖100/1000轮、热50/工作10、归属、并发追加、容量、损坏、I/O失败、只读归档及真实TTL事务。驱动 `.dev-run/architecture-loop59/run_tests.py candidate`，Python3.14兼容警告保留；无原生异常日志。

首次回退组合旧core+新STM：75通过/1失败/8取消选择，真实暴露归档缺失时旧core读缓存；不改断言掩盖。修订回退保留归档writer和_recent_conversation_history，仅基础chat接线可回旧版，80通过/4明确取消选择。原失败XML/日志/审计保留。首次脚本生成有PowerShell引号SyntaxError、随后驱动找不到rollback-build.json，均发生在生产操作之前；改为独立脚本、明确构建记录后执行，不计功能反例。

发布前已核对写者：实际conversations payload写入集中在STM；core及LangGraph节点经同一STM追加，schema注册只建表。未声称全外部写者环境穷尽。受管维护正常自动审批通过：先保存旧state/run及应用计数2，stop旧写者一次，核三原进程和8001/20249退出；再用SQLite backup接口在私有目录保存short_term.db且quick_check=ok，未将真实对话写入普通证据。不作DDL、不回填已丢片段、不还原覆盖用户数据。

仅两源+manifest原子替换后标准start一次。新run218fd481e52245fc8f64731e8569bc20；监督器27872、应用33028、同名隧道33244。旧run/计数记录保留，不手改计数。域名greenagent.top、data-prod、8001、命名隧道配置及网络保持。671非目标/保护SHA全同，新实例应用/隧道自动重启计数0/0；无额外启动、回退加载或真实模型/SDK验收请求。服务正常启动可能包含原有后台任务，不把验收请求0解释成后台流量0。

北京时间20:27核验本机与官网ready/health/map-config六项全200，ready=true、health ok、interactive=true；官网耗时约4.75/2.86/1.91秒。只代表当时状态，公网偶发连接慢仍待。生产备份保存在 `.dev-run/architecture-loop59/publication/private-backup`，仅普通材料保留其SHA和一致性结果，禁止复制原库到论文材料。

## 部署源码的隔离效果复测

命令：`python -X utf8 .dev-run/architecture-loop59/measure_effect.py`，直接绑定当前release两个源SHA、独立合成数据库、网络/模型调用0、生产数据库访问false。

| 场景 | 上线前归档条数 | 上线后归档条数 | 上线前首轮示例约束进入准备输入 | 上线后 |
|---|---|---|---|---|
| 100轮/200消息 | 50 | 200 | 否 | 是 |
| 1000轮/2000消息 | 50 | 2000 | 否 | 是 |

冷读热缓存仍50条，工作窗口10条，准备输入约405/415估算token，保持原1600预算。1000轮合成归档224829字节，累计追加约2.24秒（单次序列观察，非纯性能基准），JSON整体重写成本仍存在。效果只证明原文保留与示例约束进入输入，未证明任意语义召回/最终模型采用率/自然人收益。16MiB、180天TTL、已丢原文不可伪造边界保持。

上线SHA：STM f6dd775afc1742952fdc07fd600699031ad565050050d4e433e095f303b5c9e6；core e87dc6ec204c8d08470246ebdf6994a711627cd2ecb8568a8bb1f2c0b4f9155c。构建/测试/发布脚本、文件备份、目标及非目标SHA在 `.dev-run/architecture-loop59`，普通脱敏证据另归档。

## 未完成及下一步

- HTTP历史展示仍走旧窗口，本轮不称完整历史展示已上线；需要独立owner只读DTO及两入口合同。
- 六个Run/command协议模块仍未发布，跨库恢复、统一预算/取消及完整候选闭包继续。
- 其他A01–A11领域约束、端用途联合模型、检索/Jev先审、质量与自然人实证仍按台账推进。
- 已授权范围继续实施；真正依赖审阅、真实服务预算或测量材料时记录具体依赖，不改变完成标准。
