# 第71轮工具工作线程启动前守卫

11月15日开始，11月16日接续。[设计与维护修订](../design/agent-tool-worker-admission-loop71-2026-11-15.md)。关联A03统一取消/预算及A11执行边界验收。

## 实现

BoundedToolRuntime在提交线程检查Run后，工作线程可能延迟获得CPU。此前调用方已取消、超时或结束时，延迟线程仍进入业务函数。本轮在复制的ContextVar中、实际调用业务函数之前复用Run.checkpoint，检查本地/持久取消、整体期限、已结束Run和日志不可用。绑定Run时，工作者与等待者共用提交前计算的本次等待截止点，工具超时后即使所属Run继续，也会拒绝迟到启动。

只修改src/agent/tool_runtime.py。旧SHA为ab5c9455d7c382aca275065f797b803deb108ea7c186f17148c28f904eaae244，新SHA为adc0e02d56395fb24e4f4237d339f68b2c80e35902a893c71d08594be1193103。容量与tool_in_flight在真实Future结束回收，无Run兼容、原异常传播和既有工具调用计数通过回归。

## 验证与失败记录

17项专项覆盖正常返回/普通错误、无Run兼容、直接Runtime/真实dispatch入口、等待者先退出、工作者先发现停止、同Run继续与资源回收。使用真实ThreadPoolExecutor和Event控制交错，合成插件只记录本地计数。持久取消经隔离SQLite登记，断言迟到业务函数调用数为0，原终态记录不会被工作线程改写。

旧发布源完整17项中13失败、4通过。初期13项为9失败、4通过，随后增加反向交错四项，均在旧源复现。当前候选17项全部通过。

首轮相关测试139通过、2失败、97设置错误。97项由运行器遗漏LOOP48_EXPECTED_ROOT导致，另一个失败为Windows asyncio内部socketpair被网络审计误拦。补候选路径并仅允许标准库_fallback_socketpair栈内的回环连接。剩下的旧37用例要求目的地绕过Jev，与用户另行批准上线的规则冲突，旧源同样失败。精确排除该节点，加入现有批准规则的11项测试，保留原测试源码和失败证据。

795文件旧基线release3一次252通过、1精确排除、4条既有utcnow弃用警告。随后其他会话发布报告v2和景区修复，重新以801文件清单构建候选，在新目录运行release4，再次252通过、1同节点排除、4警告，耗时16.47秒。两次252存在重叠，分别代表不同基线验证。新基线审计1,526次SQLite连接、0越界数据库、0外网尝试，另计16次Windows内部回环socketpair。

复现命令为项目.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop71-rebased/run.py release4。首次重建时曾在构建命令尚未结束前启动测试，目录未生成导致WinError 267，没有执行用例；等构建结束后完成上述有效运行。[离线证据与复现说明](evidence/architecture-loop71/offline/README.md)。

## 发布接续

本轮已设计、已实现、已通过最新基线隔离验证、已限定部署并完成线上核验。旧795基线只完成prepare与发布前四项HTTP200，未执行apply。11月16日以801清单重新准备单文件维护，800非目标逐一冻结。

受管维护工具经独立审查补上两个故障保护。start已创建监督器但STATE尚未更新时，记录实际spawn身份并等待本次run归属确认，禁止第二次盲目启动；stop实际读取STATE时校验预期run。6项合成演练通过，覆盖正常维护、安装失败恢复、发布STATE后start报错恢复、STATE未发布、其他run接管、stop读取时发生接管。使用原受管stop/start与原进程创建参数，控制器文件未修改。演练测试不调用真实服务，生产启动次数独立记录。

北京时间11月16日07:51维护完成。应用7728、监督器14548、同名隧道进程35632归属新run c858afa9b019435fbe9e5f159ee8a059，server0/tunnel0。停止前活动stream为0。17个SQLite只读backup至data-prod/.maintenance-backups/architecture-loop71-20261116，quick_check全部ok，私有内容未进入研究归档。一次候选启动，回退0次。旧单文件与manifest回退副本仍保存在本轮publication目录。

维护后800项非目标和5项保护文件SHA通过核对，release目标SHA等于252项验收候选，域名greenagent.top、data-prod、8001、同名隧道和网络配置按原配置启动。

首次发布后四项只读HTTP复核在执行前遭自动审批服务额度错误阻止。提示属于审查无法完成，该命令没有执行。达到提示恢复时间后通过同一正常审批重试。北京时间17:42，本机和官网health/ready均HTTP200，ready=true、health.status=ok；原run及应用持续一致。未以其他工具绕过审查。线上核验完成时间与应用启动时间分别保留。[发布汇总与SHA](evidence/architecture-loop71/release/summary.json)、[官网及本机复核](evidence/architecture-loop71/release/post-health.json)。

实际命令依次为项目.venv/Scripts/python.exe -B -X utf8 .dev-run/architecture-loop71-rebased/maintain.py prepare、probe.py、maintain.py apply、probe.py与finalize.py。发布控制和HTTP探测均按工具正常审批执行。新增真实模型、地图请求均为0。

## 剩余边界

本轮验收业务函数进入前的合作式停止。已经进入插件或SDK的执行仍依赖其取消机制，检查完成后瞬间到达的取消存在合作式检查窗口。生产验收核加载、SHA和可达性，行为测试使用隔离合成材料。自然人效果、全领域任务质量及11项整体验收继续按台账推进，automation保持启用。
