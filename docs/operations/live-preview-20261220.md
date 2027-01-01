# 同城预览与已保存偏好上线
2026-12-20。依据[设计](../design/live-preview-20261220.md)、[核查](profile-report-audit-20261220.md)与用户选定的两个优先级。已上线 20261220-025156-269d90。基线 20261219-175521-ab7785，差量 13 文件，651 未动。变更前副本 .dev-run/live-1220/before。
 
- TravelHarness 在 local、choosing、route、有推荐且通过核验后传递可选索引。网页直接显示同城报告，含路线切换、已知指标对比、可用步骤与偏好试排，缺失值不作零值，碳口径不齐不报差额。同名路线逐条关联。仍须确认才锁定和记录，保留原持久文件条件。跨城、范围未知和历史无核验索引的消息不自动展示。
- 两领域优先使用明确本轮要求，再比较显式事件及滑块保存时间。历史固定 UTC 正午记录同日让位于精确保存时间。独立单轮标识，出行复核继承当前投影。滑块延迟读取不覆盖编辑，保存中继续修改不误报已保存。保持候选授权和硬约束。未引入 Kafka，未增加模型调用或清洗历史。即时性限已支持输入、当前卡片预览及保存后新规划，非跨设备主动刷新、在途重算或所有知识副本同步。预览估分和正式规划使用的算法不同。
- python scripts/publish_live_20261220.py build 后复制冻结候选，隔离 DATA_DIR 和空 ENV_FILE，关闭 Jev 和外部模型。以 .venv/Scripts/python.exe -m pytest 分组加 -q --tb=short，56 + 92 + 11 全通过。20 条既有 tracker.py utcnow 弃用警告。用 node tests/ 下 staged_ux_studio_ui_20261218、public_startup_20261219、month_ui_20261219、chat_mixer_theory_ui_20261218 四个 .cjs 验证，全部退出 0。同城预览检查 360、390、768、1366 像素。详见[命令分组及 SHA](../research/live-preview-20261220/checks.json)。
- python scripts/publish_live_20261220.py apply 经空闲和哈希检查，备份并 quick_check 24 库，发布后复核 664 个文件及受管进程 running、local_ready=True，服务和隧道重启 0。沙箱内 status 未能识别进程，受管环境复查正常。按需在空闲时用同脚本 rollback 恢复基线。
- .dev-run/live-1220 下 node load-three.cjs live.json、node check-live.cjs。Edge 匿名[28 项检查](../research/live-preview-20261220/edge-checks.json)通过，[三端首屏](../research/live-preview-20261220/live.json)哈希一致、输入可用，无脚本报错。单次公网桌面 8838ms、移动模拟 3957ms 至填入完成。未用真实账号发送，功能验证为离线合成数据，不推断用户收益。后续分离公网首字节延迟和启动渲染耗时，多次采样，同时关注自然对话中未识别的偏好表达。
