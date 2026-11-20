# 第49轮：明确澄清轮次持久化为waiting_user

2026-11-06，Asia/Shanghai。按四份入口文档续接第48轮，当前第47轮生产仍server计数2/3。本轮A03/A01只做实现与隔离候选验证，不发布/重启/维护或请求真实模型地图。

## 问题、语义与首切片

shared core中demand.act=clarify有明确分支并直接返回问题，但Run completion默认done；重启查询或原编号重放因此仍称已完成。RunJournal目前没有waiting_user枚举。不能从问号、模型文本、旧expected_slot或所有intent=question推断等待。

首切片只标记**本轮明确到达共享clarify分支**的轮次；取消分支、普通知识问答、历史待办、其他领域未知/补数/候选分支不自动升级。本次不声称已覆盖所有需确认的领域状态。

waiting_user表示本轮问题已保存并封存，等待一次新的明确用户输入；它是这次执行的不可复活终态，不是仍持有worker/账户槽的运行状态。后续明确输入以新command/run执行，沿原会话/任务/版本机制处理；旧Run仍保留其当时等待语义，不自动重放、回填为done或重新打开。旧已保存done/partial不追认或回填。

## 状态与消费链

RunContext增加显式mark_waiting_for_user(user,conversation)：校验当前owner与checkpoint，只将原done完成意向改waiting_user，不覆盖partial或失败；当前执行仍running直至正常出口。core只在clarify分支调用。成功保存时trace显示等待补充，journal步骤接受waiting_user；有保存/画像/模型失败仍按原partial/失败优先级，不伪称问题已经可恢复。

RunJournal终态增加waiting_user，finish与done/partial同样在同一写事务中_require_running并校验持久取消，不能以等待绕过取消或旧owner。失败、取消及冲突仍原规则。表中status已是自由TEXT，无DDL/新列或数据迁移；新增字面值是**语义协议变化**，不能因表结构相同假定旧读取者兼容。

CommandLedger完整接收waiting_user结果/摘要；原编号重复提交仅重放原问题和同一run，不进领域/模型/工具、不覆盖新会话状态。冷只读查询验证原归属、run状态、短期归档marker/hash后返回waiting_user与原问题，绝不把transport done当业务完成；缺产物/坏hash/身份不符继续失败关闭。取消API识别waiting_user为not_running，不插入新取消意图、删除任务或声称SDK已停止。公共方案/观测对比只读白名单识别该状态，未提交快照仍如实没有产物，不将等待变成完整方案。

前端恢复接受保存好的waiting_user结果，打开已有历史并settle旧请求编号，不再次发送规划、不继续pending轮询；trace状态显示等待补充。停止旧Run回执识别not_running/waiting_user。sessionStorage键/字段、候选确认、定位、分段地图与原JS取消/身份检查保持；只改具体枚举接收和标签，不改页面布局/参数。

产品范围九源：core、run_context、run_journal、commands、run_cancellation、travel/public_plan、travel/observation_comparison、web/index.html、web/chat-commands.js。公共codec本体/哈希和任务计算不变；旧schema/历史合同继续。暂不重构所有状态为新模块或修改任务质量评测标签/阈值。

## 验证与回退

先保留真实修前红：正常隔离GreenAgent明确clarify响应被记done、journal拒绝waiting终态。随后验证真实问答/取消负例、Run/command/trace持久状态与重开库/独立进程只读查询、重复提交零额外领域执行、同编号改内容拒绝、下一新编号可继续且旧状态不可复活、保存失败优先级、取消与finish事务先后/晚提交拒绝、跨owner/会话隔离、比较接口无快照语义。

JSON/SSE/jobs返回同一业务Run状态，transport仍按原结束信号释放账户容量；waiting不等于队列/worker仍运行。以纯Node VM运行原恢复函数/实际ChatCommands模块，模拟waiting/done/partial/pending/坏结果/身份切换，证明只打开历史和旧编号结算；不重试先前被阻断的真实浏览器或地图安全控制台。

从第47轮实际release构建本地累计Run候选，承接48两源和其他已有源；只覆盖本轮九源，冻结其余64源和原测试，排除data/reports/logs/DB/.env。持久候选沿48约定不套legacy-only main拒绝块，差异/源SHA显式绑定，release_eligible=false，不整包上线。跑受影响Run/command/恢复/取消/投影/入口及原UI合同，失败与旧skip保留；不以pytest数量代表推荐有效率。

本地回退只恢复九源before，不能让含waiting_user记录的库自动交给只认旧状态的读取者；测试库独立，生产无新记录。生产47 main/guard/manifest、46取消源、5保护SHA和状态文件身份/计数保持，不做新活性/监听族或外部服务尝试。结束写operations、PROJECT_MEMORY、A03/A01台账，标本地验证/未部署；完整等待类型/关联解决历史、队列/恢复/保留/跨库、受管停写/目标协议与发布闭包、独立质量/先审/新预算/安全地图上下文/实测仍待，11项/automation ACTIVE。

## 扩大验证后的合同补强

首相关359过3旧跳过；扩大26新+130投影时155过1旧期望失败：原名navigation的用例输入“第1天怎么安排”实际上进入clarify，旧断言要求done。保存旧测试与失败后，仅将该Run状态期望改waiting_user，并新增understanding.act=clarify断言；“无新最终快照/无额外模型与HTTP”合同保持，不把它冒称导航完成。其他旧测试不改。

mark_waiting_for_user只记录完成意向，不能自行证明问题已保存。scoped入口在该意向下，conversation_commit.saved缺失或不为严格True，必须降为partial或按原命令保存错误失败；先增加缺保存回执的真实反例再补守卫。原低层journal直接finish不伪造回答存储证明，正常GreenAgent只有成功保存才封存waiting。此补强不改变普通done轮次或失败优先级。
