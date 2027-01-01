# 沙箱、报告交付与画像即时性核查

2026-12-20。只读核查线上 20261219-175521-ab7785，与[最近发布记录](route-confirm-20261220.md)和[分阶段设计](../design/travel-energy-staged-ux-redesign-20261218.md)核对。无业务代码、生产数据、排序规则、网络、中间件或版本变更。

- 受控子进程可用，utils/sandbox.py 的 run_sandboxed 在当前 Windows 隔离测试中运行简单打印，返回 ok=True、job_enforced=True、policy=read_only。策略名和配额不证明操作系统级文件与网络完全封闭。agent/sandbox_runtime.py 审计出行 HTML 大小、CSP 与禁止模式。web/energy-report.js 使用 sandbox iframe 做摘要预览。未验证任意第三方程序隔离。
- 生产报告目录按文件名前缀有 9 份出行、47 份节能 HTML，包含历史版本和节能按日期副本，不能换算为成功人数。两种最新历史样本有滑块和日历导出标记，仍有旧版研究标语，未修改历史文件。agent/travel/route_handler.py 把城市路线设为 choosing，agent/travel/harness.py 在确认且核验通过时调用报告生成。agent/travel/skills/catalog.py 对匿名或当前位置直接跳过持久报告。agent/energy/handler.py 需成功保存并确认。建议将查看和承诺分离，当前位置保留即时预览，避免新增含定位的持久报告。
- UserProfileManager.get_profile 每次重读 SQLite，主聊天入口先做显式更新再读取画像，委托只看不存模式例外。ProfileMiningSkill 在主入口 candidate_only=True，线索不直接入库。UtilityPrefStore.set 同步提交。出行 route_handler 和 skills/catalog 的历史事件判断可能挡住手动权重，节能 planner 也有作用域偏好优先级。保存成功不能证明排序采用。没有验证跨设备推送或在途重算。
- 进程内 events.EventBus 与 stream_runs 的队列、SQLite 和 SSE 分工，USER_PROFILE_UPDATED 仅找到定义。受管环境未配置 Redis URL、Kafka 或 RabbitMQ 连接项。参考 [Apache Kafka 介绍](https://kafka.apache.org/documentation/?from_theconsensus=1)，查阅于 2026-12-20。可用同步权威写入、回读版本和通知失效满足即时性，异步队列适合次级派生，不替代提交后读取。
- 在冻结版本副本、隔离 DATA_DIR、空 ENV_FILE、Jev 关闭、模型离线环境中执行 python -m pytest tests/test_sandbox.py tests/test_chat_mixer_ladder_20261218.py -q --tb=short。16 通过，1 失败为旧测试写死 theory-showcase.js?v=20261218.4，线上已为 20261219.3。日志位于 .dev-run/confirm-1220/audit.log。另以两组独立管理器在临时 SQLite 先读后写，家庭人数从 3 改 5，另一实例立即读到 5。两领域分别保存碳排和费用权重，另一实例均读到对应权重 1.0，其他账号返回空。未发送外部请求或真实账号操作。
- 尚待确定同城预览策略和显式偏好冲突规则。未部署，回退无需操作。
