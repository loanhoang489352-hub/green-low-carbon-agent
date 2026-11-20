# A01第七工作单元：城市日程领域处理器与共同阶段合同

日期2026-11-01。心跳2026-10-31T17:23:38.026Z。承接A02结构化候选及A03 Run/CAS/journal。下一步幂等/产物完成不能继续耦合core中的模型、核验和输出拼接；先把已具备结构输入的城市日程迁入可独立调用的领域阶段，供后续产物提交使用。本轮不重排其他dirty工作、不引入新框架或模型策略。

## 范围与依据

当前core._handle_itinerary_advice仍同时读任务、生成候选、调用地图、判断覆盖、拼接最终说明。其结构候选/历史兼容合同已由第六轮验证；现在可以在保持外部返回和工具语义的前提下迁移。A01本轮只抽城市日程，导航、家庭和通用ReAct尚未迁入，不能称全部领域统一。

1. 新`agent.domain_execution`定义DomainInvocation、DomainValidation、DomainHandler阶段协议及run_domain。prepare/propose/execute/validate/finalize由同一请求顺序执行；revise为显式接口保留。当前没有经验证的自动修订策略，因此不自动调用revise、不新增模型/工具次数，不能展示虚假的修订步骤。
2. 每个真实阶段前后检查共同RunContext账号/会话、预算及取消；无RunContext的直接领域调用仍检查显式cancel_event。复用当前运行身份，禁止创建嵌套平行Run。阶段异常向上传播，JobCancelled不能被普通Exception吞掉；执行失败后不能继续finalize。通用runner不写数据库或任意文件。
3. 新`agent.travel.handler`通过明确服务端口接收state读取、画像读取、最近历史、候选生成、碳依据、响应工厂及logger，不import core、不持有整个GreenAgent。每次调用创建独立work对象，禁止模块级共享用户任务。prepare读合并任务；propose复用第六轮JSON/legacy合同；execute复用build_journey；validate按已有覆盖/未知项给出complete/partial；finalize生成原正文/地图说明和_itinerary_model。validate只检查公共地点/相邻段覆盖，不把complete称门到门可行。
4. core原方法保留兼容薄包装，构造端口和invocation后调用runner。响应中增加最小domain_execution元数据（实际阶段名、领域、验证状态与固定问题码、修订未执行），不复制画像、原始输出或内部思维。原Trace事件只在实际工作处发出，不为阶段名伪造工具调用或延长耗时。
   无公共地点证据（包括legacy空骨架）校验为partial，并将共同RunContext的交付状态降为partial；即便旧coverage的0/0误呈完整，也不能发布done。此状态只代表当前领域交付范围，不判断整个Task终结；未提供私人起点/酒店不在本轮公共覆盖scope内。
5. 请求、工具覆盖、历史、POI确认、单日/换城/缩短与JSON拒绝等语义保持。阶段分离不改变provider/参数、Jev排序、检索20题约定、生产数据库及版本CAS/持久化生命周期。最终state/STM仍由外层增强入口按原合同保存；不把runner当作跨库事务。
6. 初次独立进程验收发现`agent/__init__.py`急切导入core及LangGraph，使任意领域模块的import仍加载整个入口。改用标准模块级__getattr__惰性导出，保留GreenAgent/LangGraphAgent与__all__兼容；只有明确请求某导出类时加载并缓存，不改类定义/实例化行为。新增独立进程验证导入隔离与两个旧导出身份。

## 验证及回退

通用runner测试顺序、校验后finalize、无未请求修订、每阶段取消/预算与owner检查、失败不继续、隔离与不自动持久化；新处理器可用独立端口运行，导入不循环依赖core。实际增强入口验证共同run_id不变、旧方法仅薄包装、当前各旅行/JSON/历史回归继续通过。限定actual-release累计白名单候选相关回归，合成模型/地图与隔离库，不发真实服务请求。

所有改变先按本文档实施。本轮不部署/重启/生产迁移；阶段候选在补幂等/产物交付与任务门禁后再按既有授权限定发布。回退core薄包装和新增runner/handler接线，保持第六轮结构候选及前轮Run/CAS/journal数据，不删除用户状态。A01家庭/导航迁移、A02观察后修订与A03命令幂等/跨产物协调仍单独保留未完成。
