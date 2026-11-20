# 第50轮：家庭补数的明确提问接入waiting_user

2026-11-06，Asia/Shanghai。先读四份入口文档并续接第49轮；无其他活动执行器。A03/A01下一独立切片：只改core中的三个明确提问出口，承接已有waiting_user持久化/恢复链，不改问卷选择、解析、模型、阈值、排序、资料来源与原方案计算。

## 依据与语义

第49轮只覆盖共享demand.act=clarify。家庭明确intake_opt_in非空队列、_next_intake_response确有remaining、_handle_energy_intake_answer确实重新询问当前字段，这三条分支已经生成具体补数问题，却沿默认done封存。不能仅凭energy_intake_active、旧expected_slot、问题里的问号或历史队列推断等待：保存失败也可能带active，知识换题时旧队列仍应暂停。

三个出口在确定当前问题后调用原mark_waiting_for_user(user,conversation)：当前Run仍running至外层提交，成功保存问题才封存waiting_user；原partial/失败/取消/CAS冲突优先级不变。显式opt-in空队列返回“没有需要补充”不标等待；字段补齐或用户“够了”进入原规划，不标等待；失败的事实/跳过状态写入不标等待。已有blocked方案附带自动补数仍保持原partial，本轮不把部分方案升级为等待或改写领域validation。

waiting是当前调用已保存提问的不可复活终态，后续明确回答用新command/Run。未知值仍是未知，“不知道”按原规则只跳过当前字段；缺预算不新增模型/地图请求。旧编号仅重放原问题，不重做事实写入、计划或报告，不倒退新队列；不同账号/会话与预览level3继续隔离。没有新增问题解决关联、候选确认状态或其他等待类型；不回填旧状态。无DDL但目标读取者仍须支持第49轮新语义协议。

## 实施与验证

产品仅src/agent/core.py：显式opt-in的queue非空分支、实际无效回答重问分支、实际remaining提问分支，各增加原marker调用。_start_energy_intake签名/纯文本返回、原上下文/任务envelope、跳过/解析/画像提交/问卷顺序均保持。三个插入块可逆AST证明其余core逻辑不变，其他72个已跟踪产品源SHA冻结。

先留真实公共增强入口修前红：非空opt-in及补齐一项后仍有下一问题的轮次，understanding确为energy/update而非共享clarify，但Run/command仍done。再验证多轮新Run、冷只读/独立进程及原编号重放不改变已推进队列/画像/计划数量，终止/取消/空队列/知识中断/预览与失败负例。JSON/SSE/jobs三入口复用正常构造隔离Schema与受控响应，问答轮次没有额外真实模型/地图请求；重问分支还用受控解析边界验证当前问题与owner/取消检查。第49轮27合同与既有intake/persistence/上下文/energy handler/command恢复合同原样回归，不更改旧断言来掩盖失败。

以第47轮实际release当前manifest构建本地累计73源候选，继承第48/49轮本地实现但仅覆盖本轮一源增量；持久候选main按原逆AST规则与legacy-only拒启动分开，生产main/helper不变。排除data/reports/logs/DB/.env，隔离合成账号/数据库；禁止非回环连接，无真实服务/生产读写/进程控制。仅相关合同验证，不冒独立任务质量或全部11项验收。

## 发布与回退

本轮不发布/重启/新维护。实际生产仍第47轮；当前server计数2/3仅余一次，不能同时预留发布与回退，不改计数或扩旧D2同意。保护greenagent.top、data-prod、8001、命名隧道/网络、D1/连接/D2/46取消/47拒启动与manifest；只读指纹和选定状态字段核对不当新活性证明。

本地若回退，核当前SHA后仅恢复core本轮before，保留其他dirty与全部数据；含waiting记录的库不能交给旧语义读取者。结束写operations、PROJECT_MEMORY与A01/A03台账，保留失败/XML/log/边界、源SHA与逆AST证据。完整等待类型/解决关联、队列/恢复/保留/跨库、停写/目标依赖协议/独立质量、先审/新预算/地图安全上下文/实测仍待；11项与automation ACTIVE。

本轮新读状态文件：同run/监督器14656/应用44132，隧道身份已是29840、计数server2/tunnel5（第49轮结束时为38780、2/0）。这是相隔数小时后的新时点观察；本轮未控制隧道，未据状态文件推断重启原因或公网活性，不回改49历史。以本轮所选身份/计数为before，结束只比较本轮是否再变；配置与release指纹已核对保持。

首扩大239项为238过1新断言失败：新测试把POST幂等重放的整个state.db字节也要求不变，而原CommandLedger.complete允许刷新原回执updated_at。错误断言与XML/log留存；仅改该新测试，核对队列/任务/画像、STM字节、计划与Run数量、原回执除updated_at的全部字段不变。冷GET与独立进程仍要求两库字节不变，不能用此修正放宽只读查询。十份旧测试不改。补数新夹具同时显式绑定QueryCache.DATA_DIR与单例到本用例，消除初始跨合成目录的被阻断访问警告；没有生产库被访问，产品不改。
