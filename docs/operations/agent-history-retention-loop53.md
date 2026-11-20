# 第53轮：持久归档过期清理一致性

日期：2026-11-09。对应[设计](../design/agent-history-retention-loop53.md)。**已设计、已实现、已本地验证，未部署。**承接用户历史保留专项，不把本轮当完整Run/job保留或11项全部完成。

## 实际问题与实现

旧cleanup_expired读取本实例metadata，随后逐项无条件删除。用两个真实合成STM实例复现：旧实例认为过期、第二实例已提交新消息，清理仍返回1并删除新归档；另一个反例是缓存未过期而当前持久时间已到期，旧清理返回0漏掉。两条修前测试都因业务断言失败，非缺依赖/导入失败。

仅修改src/memory/short_term.py的cleanup_expired：实例锁内取得数据库连接、BEGIN IMMEDIATE，读取当前conversation_meta时间，在同一写事务判断并删除对应两表；整批成功后才移除本实例cache/meta/工作窗口。连接/读/锁/任一DELETE失败均回滚、返回0、固定类别日志不含原始异常文本。过期判断不读payload正文，不再调用丢失数据库锁的delete_conversation。

原180天期限、TTL临界严格小于、格式、追加协议、热窗口50、提示词预算、显式用户删除接口不改。非法/缺失/无法安全比较的混合时区时间跳过；未做时区转换或迁移。未知metadata不猜时间，无metadata的孤立payload不擅删。已有坏payload在确证metadata到期时可删，不必解析正文。

旧历史专项的一条TTL用例原仅把RAM改成181天前。现在增加合成SQL时间设置，让过期条件真实落库；保留同例的删除、旧实例重新追加不能复活原文及所有其他断言，其他54项不改。新增独立test_history_retention_loop53.py；没有更改其他产品方法。

## 验证与实际结果

驱动位于 .dev-run/architecture-loop53/run_tests.py，沿历史专项隔离环境/后台调度夹具，并审计SQLite路径、外网/DNS及子进程。只有相关旧HTTP用例使用本机随机端口；无真实模型/地图、生产数据库访问或控制。

| 命令 | 结果 |
| --- | --- |
| `python -X utf8 .dev-run/architecture-loop53/run_tests.py before` | 2条真实修前反例均失败，报告保留 |
| `python -X utf8 .dev-run/architecture-loop53/run_tests.py new` | 23通过，0失败/跳过，8.49秒 |
| `python -X utf8 .dev-run/architecture-loop53/run_tests.py regression` | 281通过=23新增+258原相关，0失败/跳过，39.24秒，4条原依赖/弃用警告，无原生异常输出 |
| `python -X utf8 .dev-run/architecture-loop53/run_tests.py candidate` | 最终23通过，0失败/跳过，3.88秒；目标模块源绑定与运行前后字节SHA守卫通过 |

23项覆盖：实际到期/有效保留、两实例旧cache与新提交、当前DB到期/本实例未知记录、180天微秒临界、缺时间/坏格式/数字/带时区/未来、其他账号有效记录、孤立meta与payload、整批第二表DELETE触发器失败回滚、连接失败/读拒绝/数据库锁、无payload读取、真正竞争写者在写事务内等待、清理先提交后旧实例新追加只留新消息、坏payload到期删除和幂等。

竞争测试使用两个真实SQLite连接和线程，第二writer在清理读取持久时间时尝试写入，确认事务完成前未提交；随后新追加只存新消息。未伪造时间token或依赖额外模型。最终专项/候选均无网络和子进程；相关回归仅12次本机连接、2个Python冷读子进程。外网及越出合成/临时目录的DB连接尝试均为0。

## 候选范围、失败留痕与依赖

- 已核对实际release `20261013-002655-93aa2b`的旧清理方法与本轮root修前方法AST相同。
- “清理后旧实例追加不复活原文”依赖用户历史专项的数据库权威追加，故候选承接该专项从实际release派生的两个源，再只替换cleanup_expired；534份其他候选源保持，未复制完整root架构改造。不是可向旧cache-writer单独发布清理方法的结论。
- 首候选测试因主代理未等构建命令完成就启动，运行到复制中的旧cleanup方法，15过8失败。报告命名unfinished-build-candidate保留，作废而不算修复回归。构建完成后新增父/子运行前与运行后目标SHA检查，再运行23全过。未规避自动审批或改旧断言。
- root只有1个产品方法和旧55专项中1个TTL夹具改变，其他569份既有源码/测试指纹保持；实际release/5项受保护文件共674指纹保持。逆AST证明其余方法/模块逻辑保持。源变化、候选依赖及测试边界见[总结果](evidence/architecture-loop53/cycle53-result.json)。

## 部署、回退与下一步

最终执行 `python -X utf8 .dev-run/architecture-loop53/finalize.py`：XML计数、源范围/候选逆AST、生产/非目标源SHA及22份证据索引重算均通过；索引见[sha256.json](evidence/architecture-loop53/sha256.json)。不是生产活性核验。

本轮没有生产写入/DDL/迁移、发布/停启/重载、STATE恢复、网络修改、真实模型或地图请求；domain/data-prod/8001/同名隧道保持。受管当前身份/加载预算的可信恢复仍是独立待办，不从历史PID/计数重建，不扩大旧D2同意。release_eligible=false。

本地回退仅恢复本轮before中cleanup_expired方法和旧测试相应SQL块，移除本轮新测试，不能覆盖用户此前历史优化或其他dirty工作。数据格式未改；旧writer仍可能截断，因此未来发布须核对完整写者与回退闭包，不能因无DDL冒称可安全任意回滚。

此切片补A03持久化清理/竞争一致性和A11异常门禁；其余Run/job/跨库保留、等待解决关联、完整依赖/停写、受管恢复、独立质量、检索/Jev先审、真实服务预算/地图授权/自然人测量仍待。11项未全部完成，automation ACTIVE。
