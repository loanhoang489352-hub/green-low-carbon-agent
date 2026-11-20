# 第二十六轮：两个final公共行程快照的只读版本比较

2026-11-02，Asia/Shanghai。承接[先行设计](../design/agent-public-plan-comparison-loop26.md)和[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，38新增/230相关、独立窄审与actual-release累计候选通过；未部署，A03/A09及11项未整体完成。** 当前会话只有root主执行，两个独立复查仅定向合成测试，没有第二全套或架构执行器。

## 实际行为与依据

RunJournal.compare_public_plans读取两个明确Run的最终公共快照，区别于loop24的采集差集。单mode=ro/query_only事务先核对两侧账户/会话范围；任一未知/foreign统一None，不先解码另一侧坏载荷。不初始化agent/store/DDL/归档/回放。抽出loop25 conn内读取函数，复用原规范JSON、整体绑定hash、guarded receipt、原采集hash/关联及SQL大小屏蔽；不是每侧各开一个读事务。

缺final快照显式not_committed，只表示本库没有该Run的final公共快照，不代表state从未提交。owned缺侧或旧schema为missing_final_snapshot，异task为different_tasks，均不返回内容差异/伪造删除。同task比较原公共值、覆盖/未知/格式等头字段、原日元数据和day+position位置槽；明确不按名称/位置推断POI身份移动或用户删除。重复POI ID出现在不同槽/日不会丢失，缺新相邻道路不会拼旧路。只显示only_left/right_public_entry，不将partial未列内容说成不存在。

公共精确相等排除本轮acquisition身份，原point/端点ID、verified_at/day_observed_at、selection、路线数值和完整分段几何保持；按canonical文本区分120与120.0。原采集refs及item ids单列，不把换Run后的不同ID称内容变化或新鲜证据。相同task_version可有不同公共内容；左右顺序由调用方指定，不自动选新/优版本。state_committed、原Run状态和response_delivery=unknown保持，failed/取消/中断已提交快照可读不等于交付。单侧原1MiB/90日/8点/4段及采集上限保持；总比较编码6MiB上限，超限拒绝而不截断。输出深拷贝，无新API/UI/schema、生成/模型/Jev/检索/排序/预算更改。

## 验证与真实失败

- 主执行器最初有两次夹具错误：漏导入observed_work；补齐后又重复finish一个activate_run已终结的Run。两份原失败XML保留，修正夹具，不改产品终态合同。随后两项修前真实缺端口失败留档，分别为正常日改与相同公共值/不同采集引用；实现后2通过。
- 初扩展34通过，补正常导航有state却无新final、partial单边点/无公共证据/未计划日等场景后最终38专项纳入230相关，全通过，44.32秒、1条既有utcnow警告。覆盖实际日改、只读冷子进程、同版本异值/反向/自比、foreign前置、legacy无DDL、原时间/几何/数值、缺段不拼、不同task、坏payload/hash/receipt/采集/status/大小、单query_only连接及WAL并发状态变化在下一次才可见。
- 独立纯投影最终9项、reader/事务最终7项通过，三个最终来源SHA一致，没有新实证产品缺陷。投影包含跨日重复ID、A/B/A槽及保留时间/数值/引用；reader包含另一连接真实提交右侧快照时前后两次读一致、foreign先于解码、SQL超载荷先NULL与冷进程不初始化agent。reader首次6过1冷进程PYTHONPATH parents夹具错误，原脚本/XML保留，修夹具后7通过；初次通过包含在最终数字，不重复累计。属于定向AI合成复查，不代表人类质量/完整安全审计。
- 两冻结来源与loop25 SHA相同；其余42前轮源SHA未变。整个旧journal模块AST除新增方法不变；public_plan原模块把抽出helper内联后AST逐节点相同，旧单侧读取语义保持。正式旧53快照、39采集比较、66观测及CAS/journal相关均通过。

最终actual-release候选**45源文件（27新增，含2离线evaluation模块）/66测试模块1777项=1773通过、4跳过、0失败**，控制台242.82秒、76条既有utcnow警告保留。38新增专项从同一最终累计XML提取，loop新增累计947，不累计重跑或独立测试。8类39foundation通过，11model/10tool admission、65受控transport，contract_passed=true但release_eligible=false；不从测试耗时推断性能或自然人收益。

## 实际命令与证据

```powershell
.venv/Scripts/python.exe -m pytest tests/test_public_plan_comparison_loop26.py -q --junitxml=.dev-run/architecture-loop26/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_comparison_loop26.py -q --junitxml=.dev-run/architecture-loop26/initial-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_comparison_loop26.py -q --junitxml=.dev-run/architecture-loop26/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_comparison_loop26.py tests/test_public_plan_snapshot_loop25.py tests/test_observation_comparison_loop24.py tests/test_public_observations_loop23.py tests/test_state_versioning_loop4.py tests/test_run_journal_loop5.py -q --junitxml=.dev-run/architecture-loop26/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop26/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop26/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop26/run_candidate.py *> .dev-run/architecture-loop26/candidate-console.txt
.venv/Scripts/python.exe .dev-run/architecture-loop26/archive_evidence.py
```

累计run_candidate通过正常自动审批的require_escalated运行，作用仅为受控localhost/asyncio/测试子进程，不新增真实服务请求/下载或生产资料外发；没有自动审批拒绝或规避。合成库/账号/temp隔离，旧4次真实模型额度不复用。归档验证45工作区/候选/原release目标SHA、两冻结输入、42保持来源、66模块/规范/旧codec精确fixture与独立来源/证据hash；失败/独立复查/原冻结输入保留。

证据：[结果](evidence/architecture-loop26/cycle26-result.json)、[来源与原release SHA](evidence/architecture-loop26/candidate-sources.json)、[最终累计XML](evidence/architecture-loop26/candidate-tests.xml)、[38专项提取](evidence/architecture-loop26/final-new-tests.xml)、[修前缺端口失败](evidence/architecture-loop26/before-tests.xml)、[230相关](evidence/architecture-loop26/related-tests.xml)、[AST与保持来源](evidence/architecture-loop26/compatibility-check.json)、[foundation](evidence/architecture-loop26/task-gate-report.json)、[投影独立报告](evidence/architecture-loop26/projection-review/post-fix-review.md)、[reader独立报告](evidence/architecture-loop26/reader-review/reader-review.md)、[总SHA清单](evidence/architecture-loop26/evidence-sha256.json)。

## 部署、回退和未完成项

未部署/迁移生产/重启。actual release、greenagent.top/data-prod/8001/命名隧道/网络及受管限制保持，不把其他dirty整包上线。回退仅恢复两冻结来源并停用新增比较入口/模块，历史快照/采集/用户记录保留，不删除状态释放重试。

本轮仅公共位置槽版本比较，不是完整PlanArtifact/profile/wiki/Decision或POI身份匹配，不提供择优/可行性/新鲜性/响应交付结论。完整产物与统一各视图、显式有界恢复/有效期/保留删除/跨库、其他领域/完整门禁/限定发布、既有auth与家庭异常延迟、独立质量与自然人实测仍待。KB K1–K4已批准范围可准备；未批标签/模型/阈值/真实请求/发布继续表格先审。11项未完成，心跳ACTIVE。
