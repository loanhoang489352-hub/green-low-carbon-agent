# 第51轮：领域执行接入缺导航条件的等待状态

2026-11-07，Asia/Shanghai。续接第50轮并已读四入口、对应实施记录；无其他活动智能体。本轮A01/A03只覆盖未取得必要起终点、尚未执行路线工具的明确补充问题。候选确认伴随既有partial产物，仍留待后续明确设计，不以等待覆盖其覆盖不足。

## 当前缺口及合同

DomainValidation仅接受complete/partial。RouteHandler在默认起点处理后仍有work.missing时不创建工具、不计工具预算，finalize只返回原明确问题，但validate强制partial，trace也显示错误/部分完成。它与已查询失败、定位不足或坏观测不同。

DomainValidation增加显式waiting_user值；run_domain保留五阶段与同一Run，在finalize成功返回并装配原领域元数据后调用已有mark_waiting_for_user。不会进入仅partial才允许的自动修订；若其他阶段或finalize失败/取消，则沿原失败，不标等待。原partial意向不能被marker覆盖。实际增强入口仍须成功保存问题才可封存waiting，缺/坏提交回执按第49轮降partial或原命令失败。裸run_domain/activate_run仍是低层执行合同，本身不提供对话存储证明，不新增自动保存或主动续跑。

RouteHandler只有work.missing非空才返回waiting_user，scope=required_route_endpoints，保留missing_origin/missing_destination问题码和原提问/缺失字段，无路线/数值/坐标/新服务调用；review trace显示等待补充导航条件而非失败。实际工具失败、无精确定位、非法观测仍partial且原诊断保持；正常观测仍complete。目的地已知但未显式给起点时，原“当前位置”默认及GPS真实性守卫不变；明确“我家”仍须用户提供本次可用地址，不替换GPS。解析、路由选择、工具参数/费用/碳排名、分段几何、候选确认及历史codec不改。

waiting是本次保存问题的终态；新明确输入以新command/Run执行，旧编号只重放原问题、不能回退新任务。无DDL/旧数据回填，但领域validation与Run语义消费方需兼容新值；不能仅靠schema一致上线。

## 范围、验证和旧合同

产品限定两源：src/agent/domain_execution.py、src/agent/travel/route_handler.py。其余71个既有架构源SHA冻结；core、预算/取消/Run/command/定位/parser与地图不改。

先保留真实增强入口缺“我家”出发点仍partial与DomainValidation拒绝waiting的修前失败。随后验证三类缺端点不构造工具/不占预算、真实新输入可查询且旧问题重放不倒退、只读冷恢复/独立进程/归属、保存失败优先、JSON/SSE/jobs同状态；共同runner等待不自动revise、finalize异常/取消不假等待、原partial优先和只读导入不初始化。合成工具/模型/数据库隔离，非回环禁止，不消费真实模型/地图预算。

旧test_route_handler_loop13中四参数用例原统一断言partial。其隐式当前位置缺GPS一支仍partial/工具admission1；真正缺端点三支改期望waiting_user/工具0/原missing_fields，保留全部起终点/路线/默认位置断言。保存旧测试及严格限定差异，其余旧函数/模块不改。不因旧名字含partial就删除反例或把GPS不足包装等待。

以第47轮实际release当前manifest构建本地累计73源测试候选，承接48–50源码但只覆盖本轮两源增量；排除data/reports/logs/DB/.env，main仍按已有legacy-only逆AST区别，不改生产main/helper，release_eligible=false。只跑受影响领域/路线/定位/生命周期/恢复/等待合同，不冒独立质量或全部架构验收。

## 发布、留痕与回退

本轮不发布/迁移/重启/新维护。最近第50轮已核验app2/3，仅余一次加载的历史限制不能自行扩张；本轮当前计数尚待可读的受管状态，不能凭历史当新授权，不改计数或扩旧D2同意。保护greenagent.top/data-prod/8001/命名网络、D1/连接/D2/46取消/47拒启动和manifest；所选状态字段若可读另存before，时点比较不当活性或公网证明，不推断自然变化原因。

本地回退仅核当前SHA后恢复本轮两源和唯一旧测试，保留其他dirty与所有数据；含waiting记录的库不得交给不兼容读取者。结束写operations、PROJECT_MEMORY及A01/A03台账并封存红/最终XML/log、源/前源SHA、旧测试差异。其他等待/解决关联、队列恢复保留跨库、停写/目标协议依赖/质量、先审/新真实载荷预算/地图安全上下文/实测仍待；11项和automation ACTIVE。

准备阶段实际：首读state.json为JSONDecodeError，随后最多3次/0.1秒间隔复核仍不可解析；前源准备在产品改动前停止，未复制或变更生产数据，失败代码已入source-before。当前state_before=null/read_status=unavailable，不伪造身份/计数或恢复旧state文件；release/5保护SHA与73源上一候选一致已核对。隔离本地实现不依赖该运行元数据，继续；发布/进程控制保持0。结束只作一次只读状态观察并如实记录未知/可读，不另作受阻监听族、外部服务或自动重启尝试。
