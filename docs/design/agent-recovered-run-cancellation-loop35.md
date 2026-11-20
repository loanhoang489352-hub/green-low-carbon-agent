# 断线后显式取消的客户端与真实HTTP验收（loop35）

2026-11-03。承接loop34的65源限定候选。A03已有持久化取消API，但断线后的客户端没有可核对的Run引用，且新路由只测了注册handler，未测真实鉴权HTTP。本轮完成这个有依赖的消费者切片；动态地图仍等待已请求的安全控制台标签，不重试被阻断的UI或另换通道。

## 行为合同

原命令GET仍为mode=ro/query_only，不初始化/迁移/回放或构造agent。在同一已拥有命令/Run读取事务内，只有claimed命令、running Run、owner_epoch一致、严格scope且新取消表存在时，附小型v1 `cancel_ref={conversation_id,run_id,schema_version}` 与严格布尔cancellation_requested。已知owner退出、未绑定、旧schema、终态或不一致不提供控制引用。引用不是授权/活跃worker证明；POST仍核canonical owner/cid/Run。坏取消关联固定不可用，不偷偷当不存在或修复。原artifact/command hash、正常done/partial结果、旧GET语义保持。

恢复面板在用户显式“查看上一轮结果”的GET得到可用且未请求的引用后，显示“请求停止上一轮”。引用仅RAM保存，绑定同account/user、identityEpoch、不可变command handle；sessionStorage仍只保存原owner/nonce，不存Run/cid/正文/定位/引用。

新停止按钮只在显式点击后工作：先重新GET该handle命令；仍pending、未requested且严格引用等于显示引用，才POST原 `/api/agent/run/cancel` 的两个字段。GET终态/404/坏引用/目标变化不POST；不会自动选择另一个Run、请求聊天/模型、重放业务或重试POST。已requested只提示等待后续边界，ack仅在精确匹配引用且服务Run cancelled时说明确认取消；not_running要求终态，不冒称SDK杀死或已存内容撤回。网络/超时/未取得回执保留待核对身份，不伪称请求未送达或自动重发。

复用原AbortController/15秒客户端等待上限与身份代次，身份切换/新会话/历史选择清引用并忽略迟到GET/POST/401，不能清理另一账号新状态。按钮/所有状态用固定文案与textContent，不注入自由metadata HTML。活动中的原stopGeneration/job Event路径保持；本轮只增加断线恢复后的显式控制。新JS helper缺失/旧页面/旧服务器时隐藏该能力，原恢复/人工重试仍兼容。只改ChatCommands资源版本，不整包发布。

## 验证和限定候选

先冻结4来源（agent.run_cancellation、agent.commands、web/chat-commands.js、web/index.html）并与loop34核对，保存无引用/无按钮反例。Node原函数+最小DOM验证显式GET→POST、旧格式、错target/owner/nonce/epoch、已requested、终态、迟到401、网络失败、双击、仅RAM/无模型重做。不是实际浏览器布局验收，不访问高德控制台。

新增真实localhost原_dispatch+正常隔离AccountManager注册/login/link/session：无token/坏token401、他人404、严格body400、本人GET/ref和POST幂等、requested不假ack、worker合作式取消后ack、冷handler不访问agent/LLM key、no-store及无新业务/生产请求。受控模型用Event暂停，本机HTTP只允许测试临时端口；不调用真实外部服务。保留实际失败和夹具修正，正常工具审批用于本机socket/子进程。

4个产品既有于累计65源，不新增schema/模型/阈值/排序/KB因子。以实际release重建明确65源候选，新增测试模块纳累计与原8类39合同门禁。root检查不当独立审阅，旧用例不放宽。实现/本地/HTTP/浏览器/部署状态分别记录。

## 回退与限制

首35项出现两个验证问题，原XML和测试源已冻结：一项合成测试绕开正常render直接begin新nonce后，错误额外期望按钮已隐藏，实际旧handle点击已正确零请求；修正测试只断言身份拒绝/nonce保留，不改产品守卫。另一项本机HTTP由沙箱WinError10013拒绝，需按正常工具机制申请仅本机临时端口测试权限，不跳过真实HTTP或改用伪session掩盖。33项已通过，不当最终完整结论。

回退4文件及版本行，保loop34表/意图和原命令nonce格式；不删用户记录或取消已接收意图。跨库提交/完整恢复/保留删除、全SDK等待即时感知及其他引擎仍待。当前不改生产/迁移/重启/外部服务，不将本地前端合同当动态地图恢复或发布。后续部署仍须限定SHA/备份/回退/受管机制与完整门禁，保原域名/data-prod/8001/隧道网络。
