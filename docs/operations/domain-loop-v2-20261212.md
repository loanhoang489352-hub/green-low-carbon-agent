# 2026-12-12 领域循环发布与验收

依据见 [设计](../design/domain-loop-v2-20261212.md)。对比上一版清单，运行文件变更为 domain_execution.py、travel 下 handler.py、proposal.py、journey.py。每次执行后保留核验范围、缺口和决策，最多一次领域修订。仅在缺候选时尝试从明确清单恢复，沿用地点约束和确认流程，无地点时跳过酒店检索并提示补充。未增加模型调用步骤。旧修订测试限定跳过前置问卷，新真实测试检查每次行程决策和次数。

首次组合测试 13 失败，Windows 临时路径包含井号导致夹具 URI 解析异常，旧修订用例也会被问卷拦截。改用全新独立临时目录并限定旧用例环境后执行以下命令，177 通过，22 警告。合成空候选只调用一次生成端口，恢复四个待核验地点，不自动确认。

    ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings --basetemp=.public-run/test-$([guid]::NewGuid())

19 个顶层生产 SQLite 库备份至 .public-run/backups/pre-domain-loop-v2-20261212 并通过 quick_check。执行 python scripts/public_server.py deploy --ready-timeout 150 和 status，版本 20261212-220831-a35543 running，本机就绪。连接中 urllib 曾收到 403，运行后 curl.exe 复查 https://greenagent.top/api/ready 返回 200。回退目标 20261212-185248-905966。

node tests/real_account_travel_e2e_20261212.cjs 走本机生产端口 8001，独立真实账号 8 轮通过并清理。未重复询问出发点，初次核验 3/4，确认后 4/4、相邻路段 2 条，跨城到达已核验，确认 4 个地点和 1 家酒店，图检索计数 1，最终报告通过 390px 浏览器渲染断言，无页面错误。deliver 仅代表当前核验范围可交付，用户确认和最终报告另有门禁。未证明图谱影响排序，未从公网逐项点击，未执行并发测试。后续补公网浏览器全流程和图谱对照试验。
