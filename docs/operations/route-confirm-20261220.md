# 城市路线确认链路修复与发布

2026-12-20，北京时间。[设计](../design/route-confirm-20261220.md) · [验证清单](../research/route-confirm-20261220/checks.json)

只读比对 short_term、stream_runs、dialogue_state 和应用日志。最新两组路线规划成功，紧接着两次公交确认均失败。12 月 20 日 01:40 的失败记录只有流式请求与 INTERNAL，未成为归档回复。同期服务日志记录 PolicyViolation。core 调用 travel.confirm，但 turn_runtime.LABELS 未注册，运行时禁止未知动作。旧测试直接调用 harness，未覆盖调度。三条同名公交只按方式提交，另有误选首条风险。未对外重发原始请求，未保存身份、定位和对话。

本次注册确认动作，新卡在服务端为每条路线生成独立随机标识，确认仍须核对账号、会话、30 分钟时限及候选。旧卡同名歧义提示重新选择，失效选择不回退成推荐项。保留原推荐排序。主动确认时只校验明确选中的可用候选，不让自动重排或修复改选，保留天气、排除、证据和归属门禁，核验通过后再记账。展示第五项可选路线，同名方案编号，未核验组合不作为可确认项。历史公开路线快照保留标识，沿用定位隐私限制。

冻结副本使用独立 SQLite、空 ENV_FILE、离线模型与模拟路线。执行 .venv/Scripts/python.exe -m pytest 各组文件 -q --tb=short。flow 53、loop 74、controls 7，后者含重跑的 6 项，共 128 项不同用例通过。新测试覆盖聊天入口、stream-trace、/api/runs 与 execute_run、相同命令重放、无效或歧义标识和自然语言选择。合成同名第二、第三条分别对应 92 和 78 分钟，断言确认不重新规划。执行 node tests/ 下清单列出的 4 套浏览器测试，均通过。浏览器合成点击和后端流式回放分别检验，未使用生产账号确认或调用真实地图。

python scripts/publish_confirm_20261220.py build、apply。两次内置预检、24 个库在线备份并 quick_check，备份位于 data-prod/.maintenance-backups/pre-memory-20261219-175521-ab7785。由 20261219-162534-ecc785 限定叠加 7 项，657 项保持原版。核验线上 664 个文件哈希。[发布回执](../research/route-confirm-20261220/published.json)。node load-three.cjs live.json、node check-live.cjs 在 .dev-run/confirm-1220 执行，[首页](../research/route-confirm-20261220/live.json)桌面和移动公网可输入分别为 6.836、6.906 秒，页面哈希一致。[Edge 检查](../research/route-confirm-20261220/edge-checks.json)本机公网 26/26 通过。未修改 Jev、代理、地图评分与生产数据。原失败卡片没有唯一标识，刷新后需重新规划。观察自然请求的确认成功率和错误类型。回退前检查空闲与当前指针，执行 python scripts/publish_confirm_20261220.py rollback，复核原版本和公网，不覆盖数据库。
