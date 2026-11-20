# A01/A03第十二单元：家庭节能共同领域处理器

2026-11-01，接21:23心跳，承接loop11正常schema任务gate。已读memory/loop/审查/台账，前轮无运行中的发布或验收。现core._handle_energy_planning仍398行，混合画像合并、规则规划、可选模型比较、保存和报告；城市日程已接共同runner，家庭尚未接。以actual-release累计限定候选为基线，不扩大模型/排序/检索策略。

## 迁移合同

新增agent.energy.handler，使用已有DomainInvocation/DomainValidation/run_domain；core原方法保留兼容薄包装。通过明确端口读取主画像、任务、历史、委托权限，合并线索、保存确认事实、构建已有ContextPack、构造响应和记录日志；不持有或导入整个GreenAgent。每轮独立work对象，不用全局用户工作区，不建立第二个Run。

- prepare：正常读取/合并确认画像、家庭快照、当前task优先级、本轮明确线索和weekly排除，确定可信委托级别。保持SQLite事实优先、Wiki非事实和本轮偏好优先；不新增参数或事实推断。
- propose：调用一次现有EnergyPlanner，保存原候选action记录用于后续核对；保留守卫、定性/缺信息分支和原明确事实写入政策。既有事实写入仍早于可选模型，逐次提交前检查owner/cancel/预算；此轮不声称取消回滚已经保存的事实，也不以runner替代跨库事务。
- execute：仅在原配置允许时调用已有一次有界模型解释/合法ID排序，沿用ContextBuilder、Wiki、历史、ContextPack、调用参数和apply_review_order；不新增模型请求或Jev策略。缺模型/失败保留原规则方案，取消与RunBudget停止不得被可选解释的Exception兜底吞掉。
- validate：真正检查最终行动ID唯一、与原守卫候选同集合且每条记录未改写（仅次序可变），缺source_ref拒绝提交；blocked方案为partial并带固定原因码，不把缺关键资料说成已完成个性化定量方案。可选解释降级但规则行动有效时，scope仍可complete。校验为guarded_household_actions，不声称端用途/组合净收益或实测。
- finalize：保持原缺信息/定性正文；正常计划保存最终顺序、今日卡、推荐卡、受控家庭卡及HTML报告。计划/事实/报告每个写边界复查同Run或直接调用的cancel_event；失败回执沿用，不因报告失败抹掉已完成计划。报告渲染后停止不能继续写文件；已写计划/文件不自动回滚，清楚记录先前副作用边界。

共同runner在每阶段前后执行当前Run/owner/cancel/预算检查，保留实际阶段元数据，不伪造工具调用/内部思维/等待。revise接口显式未启用，没有额外模型修订。直接领域调用也可传cancel_event；增强、SSE、jobs沿用外层Run/CAS/命令/STM最终保存。导航/通用引擎和自动修订尚未迁入，A01未整体完成。

代码调查补录：原方法的可选模型解释捕获Exception，会把RuntimeLimit也当普通解释失败；本轮显式向上传播预算停止。原can_save只限制事实/计划，HTML报告写文件却无权限条件；本轮使委托级别3预览不落报告、不返回持久化报告链接，保留当页受控卡片。报告是可选产物，正常允许保存时仍按原能力URL生成，不扩报表权限。无效模型/报告诊断只返固定原因，不将异常原文带入公开响应。

LLMReasoner.explain内部也会捕获Exception，不能只改外层except：Adapter将预算/范围/journal停止保存于本次调用的局部stop_errors并重新抛出，reasoner即使回退返回，execute也立即原样传播停止，不新增模型重试或改其他reasoner入口。每次真正写入前重新核对可信委托级别；开始为预览不在本轮自动升级，开始可保存但期间改为预览则以固定权限变化错误停止，先前已提交内容仍不回滚。新家庭prompt位置加入离线gate的prompt hash绑定。

专项首轮20通过2失败，失败在ContextBuilder使用前一用例的KG单例路径，隔离守卫阻断后未触达预期provider回调；不据此称取消/时限失效。正常构造fixture对kg_store单例及默认DB也按每例重置，仍使用真实KG schema，不放宽连接守卫。首次XML保留；补固定诊断投影验证，修夹具后再运行相同取消/时限用例。

兼容补录：所有措施已做/明确排除时，原planner可合法返回空候选；不能将该情形与模型删除候选混为非法。原集合为空则返回partial/no_new_applicable_actions并解释没有新行动，不对空池调用可选模型；原集合非空却被删减仍拒绝。既有排除不撤销，不凭空补家电/措施。家庭JSON/SSE/jobs增加正常schema的同序产物与命令可读合同。

## 验证、发布和回退

先冻结迁移前方法源码到本轮证据，再逐段迁移；既有测试不得因移文件降低断言。新增独立端口/独立进程无core导入、共同阶段/同Run、blocked partial、正常schema模型排序/计划卡报告/历史一致、双调用隔离、非法候选阻断、阶段间和模型/报告后取消、预算停止不降级继续保存、委托preview无计划/事实写入等合同。使用loop11正常构造fixture与任务gate重跑；模型/地图均受控，旧4次不复用。

以actual-release白名单构建候选；新增handler与本轮必要接线才加入，保护其他dirty代码/config/KB。真实provider/独立审阅/检索Jev20题/实测边界继续保留。本单元不发布/重启/生产迁移，候选验证后operations/memory/台账/SHA留痕，再继续导航/全provider预算及发布门禁。回退core薄包装与新增handler接线，保留Run/状态/STM/用户消息与已保存计划，无数据逆迁移。
