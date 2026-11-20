# Loop第九轮：客户端命令身份与只读结果恢复

实施日期2026-11-01，承接18:07心跳，期间同目标心跳合并到当前执行，没有启动重叠工作。先写[设计](../design/agent-command-recovery-loop9.md)，再实施。**客户端编号/原入参保留、只读完成结果核对及显式恢复已实现验证，未部署；A03/A11整体仍未完成。**

## 实际改动

- 新鉴权GET `/api/chat/commands/{32hex}`直接以只读SQLite连接核对当前账号的命令、终态Run、原STM marker、响应schema/hash及正文。缺文件/旧表/跨账号同为404；坏或已删除产物unavailable，存储故障固定503。它不导入或初始化agent，不读画像、不调用模型/地图、不迁移或补写回执。Run终态且staged产物有效但ledger未完成时，只读返回并标记receipt_pending。pending不表示旧worker仍然存活。
- 能力协商增加commands_version=1，新增静态资源chat-commands.js。支持的增强请求生成安全随机32hex编号；同页RAM冻结原消息、cid、start_new、plan_action及定位。sessionStorage仅保存账号和未确认编号，不存原文/定位/令牌。旧能力/旧资源路径保持兼容，显式重试前重新协商，回滚后不能带原编号偷偷降级提交。
- SSE无done、POST响应丢失或job404后先提供只读核对；done/partial经用户点击打开原历史及原地图，不再发聊天POST。404仅在原RAM body仍在、能力仍支持且用户再次点击时复用原编号和完整body重试。刷新保持空白新会话，仅提示手动查看；新对话/历史/身份代次使旧回调失效。同账号自动401可保留最小编号，异账号和显式退出清除。
- 修正目视发现的断线空“实时执行过程”：无真实span移除空框，有span标连接结束；缓存静态Trace保留，不虚构新过程。恢复结果投影去掉本地报告路径/凭据诊断，保留合法公开报告URL和地图字段。320/390/1280布局验证及390截图目视通过。

## 验证及失败记录

新增Python恢复测试19项和静态资源1项，**本轮20项新pytest，loop累计234项**。覆盖隔离真实SQLite只读authorizer、独立进程无core导入、跨账号/旧schema/故障、终态/staged/partial、活动pending、坏hash/marker/正文和私密诊断过滤。既有polling能力断言同步协议字段，不计新用例。

actual-release白名单候选累计**26个应用文件、11个新增应用文件**，42模块最终**1005项=1001通过、4跳过、0失败，190.39秒**。4跳过仍为旧1高德/3Jev真实可选项，52条既有utcnow告警。全套重跑及既有新增覆盖不重复累加。源码/前端/配置/知识库其他部分来自实际release，不复制生产data，不混入其他dirty改动。

另有纯JS10组合同与Edge新增15个场景通过；共5个脚本包括新合同/恢复及既有chat、auth、map/history回归。外部API一律合成拦截，未调用真实provider。恢复覆盖丢失SSE done、丢失POST响应、job404、刷新手动GET、精确编号/body/action/location重试、pending及三种宽度、身份401/异账号、迟到新对话/历史、旧能力及能力回滚、停止状态、静态Trace与已有span结束。

保留以下非成功记录，不将复查包装成已定位修复：

- 初始Node解析Playwright缺少NODE_PATH；改用本机已有C:/Users/25034/node_modules，无安装或下载。
- Trace专项首次断言使用折叠details的innerText而失败；测试改为显式展开静态Trace/检查有意折叠的textContent，应用不为断言改变折叠行为。失败日志与修正后15场景通过均归档。
- 旧auth脚本一次等待轮询401后的sessionId更新超时。无应用改动，独立诊断脚本及原脚本两次限定复查均通过；**根因仍未确定，不能称已修复或稳定性完全通过**。原失败日志、复查记录保留，A11发布门禁继续跟进。

主要命令（候选在.dev-run中，受控浏览器使用已安装Edge/Playwright）：

```powershell
.venv/Scripts/python.exe .dev-run/architecture-loop9/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop9/run_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop9/run_ui.py
.venv/Scripts/python.exe .dev-run/architecture-loop9/finish_ui.py
.venv/Scripts/python.exe .dev-run/architecture-loop9/archive_evidence.py
```

证据：[结果](evidence/architecture-loop9/cycle9-result.json)、[最终XML](evidence/architecture-loop9/candidate-tests.xml)、[模块集](evidence/architecture-loop9/test-modules.json)、[源SHA](evidence/architecture-loop9/candidate-sources.json)、[diff](evidence/architecture-loop9/candidate.diff)、[浏览器组合](evidence/architecture-loop9/ui-tests.json)、[15场景](evidence/architecture-loop9/ui/result.json)、[390截图](evidence/architecture-loop9/ui/pending-390.png)、[鉴权首次超时](evidence/architecture-loop9/auth-before-recheck.log)、[限定复查1](evidence/architecture-loop9/auth-recheck-1.log)、[限定复查2](evidence/architecture-loop9/auth-recheck-2.log)、[证据SHA](evidence/architecture-loop9/evidence-sha256.json)。

## 部署、限制和下一步

**未部署、未重启、未迁移生产schema、未改线上配置/域名/隧道/网络。** 26项工作区与候选SHA一致；实际release路径及目标SHA等于构建前值。真实模型/地图请求0，未外发生产资料，未复用旧4次额度。当前线上仍为前批已发布修复。

命令GET不冷初始化，但用户显式打开历史仍走legacy handler.agent；进程重启后整个恢复UI仍可能等冷启动。下一A11单元拆开该只读路径并补验收。一般Graph/其他领域未全部迁到统一命令产物保存，不能以当前城市日程/家庭受控用例推断所有入口同等完成。

A03未完成业务续跑、跨state/profile/household/STM/report原子协调、全部provider预算和保留治理仍未完成；A01剩余领域、A02完整修订、A09完整版本关系及A11任务质量/稳定性/发布门禁继续。新JSON真实provider遵循须先准备具体合成载荷、次数、脚本及标准，再申请新额度；Jev/检索20题先审及自然人实测依赖保持。

回退仅撤本轮GET/能力字段/资源/页面接线，保留既有命令/Run/STM记录与用户消息，不重放或删除未完成业务；当前无需线上回退。下一单元先做历史只读恢复和任务门禁，再剩余统一领域执行及限定阶段发布。心跳ACTIVE，无当前必须用户操作项。
