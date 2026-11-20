# 第二十八轮：公共快照引用关联响应、历史与命令产物

2026-11-02，Asia/Shanghai。依据[先行设计](../design/agent-public-plan-reference-loop28.md)、loop25–27及[逐项台账](agent-architecture-loop-progress-2026-10-31.md)。**已设计、已实现，23新增/241相关、独立定向复查及actual-release累计候选通过；未部署，A03/A09与11项未整体完成。** root唯一主执行；两个独立复查只做窄范围，不启动第二全套或架构执行。

## 实际行为

新增纯public_plan_reference模块定义严格小型locator：稳定snapshot/run/task/version/state_revision/绑定hash，加固定schema/scope/state_committed/response_delivery unknown。字段白名单与类型、ID、版本及hash校验，不包含正文/payload/坐标/画像/Wiki/路径。引用不是授权、签名、交付或有效期证明，历史冷投影仅格式验证，目标内容仍需原鉴权GET验证所有权/完整性并核对digest。

DialogueStateStore.save默认/plain/guarded旧调用仍返回None；显式final保存才在原CAS/receipt/snapshot同conn读取已写入的六字段身份，严格构造且新SELECT后再checkpoint，原commit成功与guarded revision同步后返回。没有提交后另开读连接，不提前写RunContext成功标志，不改record_public_plan返回或schema；故障/停止/冲突不返回引用，原final事务rollback。

core清除领域adapter同名保留字段，仅使用本轮final保存返回的引用放入响应personalization_info。导航/普通保存不指向旧“最新”快照。统一STM保存前核对本轮Run/travel intent，把独立副本与正文、presentation和command_marker同一次消息事务保存到assistant metadata。历史owned assistant投影显式可选引用；坏/未知省略但保留正文/卡片，user消息不复制，不回填旧记录、不读任务库验证locator或自动恢复。

同文本已落库兼容分支：本轮有引用时必须验证已有metadata的严格引用相同才saved=True；缺/坏/异值为saved=False沿原消息保存失败合同，不补旧消息、不追加重复轮次。无引用旧分支不变。任务库与STM仍是先后两事务；STM失败保留已提交snapshot/ref，无命令partial/notice，带命令原CommandUnavailable，不称跨库原子或浏览器已收到。

commands原canonical/hash和payload白名单未变，personalization_info原本就参与hash，新引用自然进入新产物；旧无引用blob保持原bytes/hash，不重算回填。正常重放、后续日改后旧命令冷恢复仍指原Run，0额外模型/工具/生成/快照。地图presentation泛字段白名单及卡片/前端均未改，完整PlanArtifact/各视图统一仍待。

## 验证与真实失败

- 修前正常城市live与同轮owned历史因缺引用各1失败，初实现2通过。主定向同文本wrapper发现2个实证边界缺陷：stored schema=True/1.0因Python dict数值宽松相等误saved=True，而冷历史会省略该坏引用。冻结初实现core与失败XML，先补设计，再对stored metadata用optional_reference严格规范后比较，原4项修后通过。未证明线上产生该shape，不包装成生产事故。
- 23新增专项全过，纳241相关全过，44.03秒、1既有utcnow警告；包含同事务读取/commit后返回、commit故障不增revision/无snapshot、SELECT后取消/deadline原异常、默认None、命令重放/日改/冷恢复、导航无伪引用、坏历史引用省略正文/omitted卡保留、STM失败有无命令合同、JSON/SSE/jobs各自Run引用与同轮持久化一致。
- 独立投影/回放最终13通过，初12及补旧blob单例均包含于13，不重复累计；验证同文本matching/missing/different-digest不重复轮次、缺ref命令失败但snapshot保持、真实隔离执行/重放/日改/冷恢复引用和旧canonical/hash不变、坏/旧引用及省略卡片语义。
- 独立事务/历史9个唯一检查分8+1通过；commit失败/SELECT后取消/坏身份插入/第二final冲突均不返回新引用，默认save兼容；历史仅格式投影、无任务库不升级authority、query_only禁DML/DDL/ATTACH、冷进程不导入agent/STM/journal/task writer且文件SHA不变；补真实core STM失败快照/ref保留且saved=false/Run partial。
- 两个独立任务曾遇平台服务用量限制，未把中断时结果当验收；在提示本地11:12可重试时点之后（实测clock 03:16:56 UTC=11:16）正常恢复，同模型/同工具未绕限制，最终结果才计通过。它不复用应用旧4次真实provider额度，不是模型收益证据。
- 三冻结来源与loop27 SHA核对；AST只允许core.chat_enhanced/_chat_enhanced_impl、DialogueStateStore.save与archive._display_message改变，其余模块内容保持。另43前轮来源SHA未变，commands/presentation模块保持。最终独立10/7产品来源与候选核对，不从用例数量推导人类质量/安全保证。

最终actual-release候选**47源文件（29新增，含2离线evaluation模块）/68测试模块1849项=1845通过、4跳过、0失败**，控制台245.55秒、76条既有utcnow警告保留。23新增专项从同次最终累计XML精确提取，loop新增累计1019，不累计重跑或独立检查。8类39foundation通过，11model/10tool admission、65受控transport，contract_passed=true但release_eligible=false。不从测试数量/耗时推导自然人质量、收益或性能提升。

## 命令、发布和回退

```powershell
.venv/Scripts/python.exe -m pytest tests/test_public_plan_reference_loop28.py -q --junitxml=.dev-run/architecture-loop28/before-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_reference_loop28.py -q --junitxml=.dev-run/architecture-loop28/initial-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_reference_loop28.py -q --junitxml=.dev-run/architecture-loop28/strict-history-before.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_reference_loop28.py -q --junitxml=.dev-run/architecture-loop28/strict-history-after.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_reference_loop28.py -q --junitxml=.dev-run/architecture-loop28/expanded-tests.xml
.venv/Scripts/python.exe -m pytest tests/test_public_plan_reference_loop28.py tests/test_public_plan_snapshot_loop25.py tests/test_history_readonly_loop10.py tests/test_command_receipts_loop8.py tests/test_command_recovery_loop9.py tests/test_state_versioning_loop4.py tests/test_public_plan_http_loop27.py -q --junitxml=.dev-run/architecture-loop28/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop28/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop28/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop28/run_candidate.py *> .dev-run/architecture-loop28/candidate-console.txt
.venv/Scripts/python.exe .dev-run/architecture-loop28/archive_evidence.py
```

专项/相关与累计通过正常自动审批require_escalated运行，仅受控localhost/asyncio/测试线程或子进程，合成数据库/账号/temp隔离。0新增真实provider/地图请求，旧4次不复用，无生产资料外发、自动审批拒绝或规避。

归档核对47工作区/候选及原release目标SHA、三冻结输入/43保持来源、68测试模块/规范/旧codec fixture及独立10/7产品来源和证据hash。证据：[结果](evidence/architecture-loop28/cycle28-result.json)、[来源与原release SHA](evidence/architecture-loop28/candidate-sources.json)、[最终累计XML](evidence/architecture-loop28/candidate-tests.xml)、[23专项提取](evidence/architecture-loop28/final-new-tests.xml)、[修前缺引用失败](evidence/architecture-loop28/before-tests.xml)、[严格历史修前反例](evidence/architecture-loop28/strict-history-before.xml)、[反例修后](evidence/architecture-loop28/strict-history-after.xml)、[241相关](evidence/architecture-loop28/related-tests.xml)、[AST与保持来源](evidence/architecture-loop28/compatibility-check.json)、[foundation](evidence/architecture-loop28/task-gate-report.json)、[独立投影/回放](evidence/architecture-loop28/projection-review/post-fix-review.md)、[独立事务/历史](evidence/architecture-loop28/transaction-review/transaction-review.md)、[总SHA清单](evidence/architecture-loop28/evidence-sha256.json)。

未部署/生产迁移/重启，不动greenagent.top/data-prod/8001/命名隧道/网络/受管限制，不整包上线其他dirty。回退恢复三冻结来源并停用新引用模块；保留新旧snapshot/消息/用户记录，不删数据释放重试。

完整产物/profile/wiki/Decision/统一各视图、交付/显式有界继续/有效期/保留删除/跨库、其他领域/完整门禁/限定发布、既有auth和家庭异常延迟/独立质量/自然人实测仍待。KB K1–K4已批范围可准备，未批标签/模型/阈值/真实服务/发布继续具体表格先审；11项未完成，心跳ACTIVE。
