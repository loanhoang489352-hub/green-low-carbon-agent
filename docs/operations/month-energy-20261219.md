# 家庭节能草稿、确认和执行提示

2026-12-19。依据[设计](../design/month-energy-20261219.md)完成源码与隔离检验，发布由主线统一处理。基线 `20261219-043353-fce408`，改前 `src/agent/energy/{handler,household_store,response}.py` 逐个 SHA 和受管制品相同，备份在 `.dev-run/month-energy-1219/before`。

**取证。** 复用[只读快照函数](../research/memory-continuity-20261219/audit.py)，仅查询 11 月 19 日 23:11 至 12 月 19 日 23:11（UTC+8，末端不含）。stream_runs 取 created_at 区间，按 user_id 和 conversation_id 分组，按时间排序。375 条记录中 intent=energy_planning 为 33 条、24 组。按 personalization.energy_plan.status 数得 26 个草稿、1 个 active。草稿中 19 个超过三项，按 len(message) 和 finished_at 减 created_at（秒保留一位）分别求中位数得到 824 字符、8.95 秒。仅三条有明确 plan_stage，配对唯一的 confirmed 和同组上一份草稿，画像与行动顺序未变，ID 变了。另按 short_term 的 last_activity 本地时区检查 94 组活跃归档，其中 23 组，共 27 个助手条目有节能结构标记，和流意图计数口径有别。全期跨版本，未把样本量当作转化率。未存用户内容和标识。

**实现。** 简化草稿首屏，突出一件何时可做的行动与两项备选，完整计算、来源及约束仍在方案，模型审阅后再绑定执行提示。会话确认读取服务器持有的草稿，核对归属、任务和版本、当前家庭事实、守卫、金额、权重及行动集。匹配才沿用原 ID 与已展示顺序，并跳过重复模型说明。SQLite 单事务核对原始草稿内容和状态后晋升，仅成功时归档旧生效方案。变化要求重审，竞争或保存失败不出报告，预览不提供确认。无状态旧内部接口保留旧兼容行为。没有改模型、排序、Jev、数据表或既有委托要求。

**验证。** 创建隔离 DATA_DIR，设置 PYTHONPATH=src、空 ENV_FILE、HF 离线、Jev 关闭，使用受控模型和隔离 SQLite。运行 `.venv/Scripts/python.exe -m pytest tests/test_month_energy_20261219.py tests/test_energy_fast_response.py tests/test_energy_handler_loop12.py tests/test_household_constraints_loop30.py tests/test_travel_energy_staged_lifecycle_20261218.py tests/test_energy_personalization.py tests/test_profile_context_core_20261022.py -q --tb=short`，105 项通过（新 9、已有 96），报告 `.dev-run/month-energy-1219/regress2.log`。首轮测试因未创建隔离目录及合成账单更新未生效失败，创建目录后改用画像管理器写入并断言读回。覆盖按钮与自然语言确认、同命令重放、草稿金额篡改、其他任务、跨用户、缺失、更新账单、并发抢先消费及提示一致性。验证了无二次模型说明，未测真人体验、真实推理耗时或实际减排。原假设可进一步对照每轮需读文字、改动后误确认率、校准耗时和行为执行率。回退原发布指针无需删除新增会话或恢复数据库。
