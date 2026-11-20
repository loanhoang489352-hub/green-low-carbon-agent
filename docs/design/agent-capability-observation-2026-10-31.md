# A11第二工作单元：不触发初始化的实际能力观测

日期：2026-10-31。依据用户持续架构改造loop授权，承接capabilities纯投影15项通过。先设计后操作。本单元在工作区实现并隔离验收，待与A01–A03组成限定候选后发布，不单独消耗当前监督器仅剩一次app重启额度。

## 现状与目标

实际release与工作区main.py/system.py字节一致，可按已冻结基线增加观测；core/其他dirty不改。`main.get_agent`已有锁与成功后发布实例，继续保留。现行ready只检查accounts，监督器依赖其语义，不能直接改成未初始化返回503导致重启循环。新增`GET /api/agent/capabilities`，保留旧ready，明确旧ready为数据库可达/进程可接HTTP，新增端点才报告本地领域执行前置条件。

## 合同

1. 新`server.startup_observations`用进程内线程锁记录unknown→starting→ready/failed，尝试generation防迟到完成覆盖重试。仅main实际构建开始、成功、异常时更新；读snapshot不导入main、不调用get_agent、不等待初始化锁、不读取用户资料。失败只保存固定状态，不保存异常/路径/密钥。
2. ready时记录已构建实例的rag_enabled布尔观测；未知仍unknown，不以配置推定成功。此信息是初始化时本地加载状态，不是外部模型或检索持续健康证明。没有真实提供商观测时旅行工具保持unknown，不能把API key存在当ready。
3. 新只读schema probe使用SQLite URI mode=ro、短连接超时、PRAGMA query_only/table_info。只检查固定accounts/sessions、profiles、conversations/conversation_meta和家庭profiles/plans必要列，不SELECT用户行，不创建目录/表、修补缺列或输出路径/异常。缺库/缺列/损坏返回固定原因码。家庭schema失败只阻断energy，不使基础chat错误地失败。
4. energy_rules只看已载入模块的类/模板可用观测，不主动导入/构建planner。未知保持unknown。本地规则loaded不能描述成真实个性化收益验证。
5. `build_capability_report`扩展可选energy_storage_state：旧调用省略时沿用共用storage以保持首轮合同；真实probe总是显式传家庭schema结果。报告标明`external_provider_checks=not_performed`和有限scope。端点返回200表示观测请求成功，各capability.ready分别表达业务前置条件，不把报告HTTP200误解成全部ready。
6. 旧`/api/ready`继续使用原readiness_probe但增加固定scope说明，不触发新probe或模型；现有返回ready/detail语义不变。公开新报告仅状态码、固定依赖名、schema通过/失败，没有账号/文档/密钥/具体路径或异常内容。

## 验证与回退

隔离测试正常/缺失/旧表/损坏库及无副作用，AST执行真实main初始化函数验证starting、failed可重试、并发一次构建和snapshot非阻塞；真实system路由使用agent访问即失败的handler，证明端点不初始化。相关concurrency及errors/health合同在干净release候选跑必要子集，避免旧health测试触发网络模型加载或用生产库。保留首轮15项，不累计重跑为新增测例。不得发新的真实模型/高德请求。回退只移除新路由/调用与新增模块，保持ready及原初始化锁；当前不改线上文件/数据。

完成本单元不等于A11整体完成：实际启动/HTTP观测接通后，仍待独立候选、任务级质量门禁及后续发布证据。A01–A03的Run生命周期与提供商工具观测将逐步接入，不能将unknown静默改ready。

实施核查补充：Schema Registry仍含legacy accounts.id/sessions和profiles表，而运行AccountManager实际用accounts.account_id/user_sessions/account_profiles，UserProfileManager实际用user_profiles.profile_data。能力probe必须按真实读写模块的必要列检查，不以旧Registry表存在当运行可用。正常测试库使用真实运行模块的CREATE DDL（AST只提取字面SQL，不导入/执行构造器或连接池），并增加旧Registry-only库不就绪反例。本轮不迁移Registry或生产库；该多入口schema归属差异保留在后续统一生命周期/schema合同待办。
