# 经验门禁、200 人容量与 Neo4j 恢复：实施及验收

日期：2026-12-12。对应[设计](../design/remaining-acceptance-rsi-capacity-neo4j-2026-12-12.md)。不含真实用户对话、定位或凭据。

## 改动

- `ExperienceStore.evidence` 新增 `provenance`，既有库幂等迁移为 `manual`。仅由解析确切 JUnit 案例的 `record_test_report` 写入 `junit`；候选发现中的失败测试及留出/旧成功回归均要求该来源。手写 `record(kind='test')` 即便标为通过也不能激活经验。JUnit 来源仍由本地评审者提供，不证明测试本身独立或质量充分。
- 目的地替换解析拒绝“一个别的城市”之类无可执行城市的占位表达。整城修改测试按现行对话澄清门禁更新：城市变更写入任务状态，缺日期时不提前生成地图或报告。
- 新增 200 个隔离身份的本地 HTTP 聊天作业测试，覆盖请求、排队、轮询、完成和用户结果隔离。测试使用固定模拟任务，不调用真实模型、地图或生产数据库。
- Neo4j 原生 `windows-service install` 在现有 console 进程占用日志时配置校验失败，未中断图谱。新增幂等的 `scripts/neo4j_autostart.ps1`，注册当前用户 `GreenAgent-Neo4j-Autostart` 登录任务；端口已开时不启动第二个实例。任务仅在用户登录后运行，未完成无人登录时的 Windows 服务自启。

## 验证与证据

- `.venv\\Scripts\\python.exe -m pytest tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py tests/test_chat_concurrency.py tests/test_session_state_20261212.py -q`：58/58 通过。合并运行最初出现 2 项旧跨城测试失败；一项是泛称城市被误写入，已修复；另一项旧测试要求在信息缺失时立刻调用工具，与现行澄清流程冲突，改为验证等待用户及不输出旧路线。复跑全绿。
- `.venv\\Scripts\\python.exe -m pytest tests/test_chat_concurrency.py::test_two_hundred_http_chat_jobs_complete_without_cross_user_results -q -s`：模拟 HTTP 200/200 完成，P95 1.046 秒，最大 1.098 秒，执行线程 8，无跨用户结果。仅为本机无付费任务的传输与队列容量，不代表 200 个真实 LLM/地图请求的响应时间；未测系统资源峰值。
- `compileall -q src scripts`、目标 `git diff --check` 通过。生产 19 个 SQLite 库通过在线备份 API 存至 `.public-run/backups/pre-remaining-acceptance-20261212`。发布候选 `20261212-102406-07b29c` 含 886 个资产文件，未含 `.env`/SQLite，目标代码哈希一致。
- Neo4j 7474 返回 200；登录任务已注册为 `Ready`，手动执行后 `LastTaskResult=0` 且 Neo4j 仍返回 200。未重启操作系统，因此开机后自动恢复尚未实测。
- 生产经验收件箱只读聚合：待审 3、撤回 4。没有把真实点踩伪装成失败测试；生产经验开关保持关闭，尚无通过独立真实留出任务的活跃规则。Agent RSI 流程及防伪门禁已实现，泛化效果尚未通过验收。

## 上线与回退

- 受管 stop 旧 run `6cdee5a50540490a96ae1a76486f786a`，首次新 run `430641504bfa42f3a1853c19d4c6f3e3` 本机就绪但隧道出站被限制、公网 502。按受管流程停止并在正常出站环境重启同一候选，新 run `8d27575338a1406f8762c163eba114bd` 为 `running`，server/tunnel 重启计数 0；本机与公网 `/api/ready` 均 200，Neo4j 7474 200。未修改域名、DNS、隧道配置或生产凭据。
- 当前代码候选已上线，旧 release `20261212-100347-aac093` 保留为代码回退点；数据库在线备份独立保留，恢复前须检查新 run 的写入。登录任务可通过 `Unregister-ScheduledTask -TaskName GreenAgent-Neo4j-Autostart` 撤销；未执行回退。
- 尚未完成的产品级验收：用隔离账号和真实模型/地图限额测量 200 人同时使用、开机且未登录时 Neo4j 恢复、来自真实失败的 Agent RSI 留出任务与旧成功任务前后对照。不能宣称这些达到一流 Agent 或倍数提升。

## 最终并发迁移修正与发布

- 最后复核发现旧经验表首次迁移时多请求可能同时执行 `ALTER TABLE`。现在只在另一进程已添加相同字段时将此竞态视为幂等，其他 SQL 错误仍抛出；24 个并发写入的旧 schema 迁移测试通过。经验与容量定向测试 23/23 通过；加上前述其他分组，共 59 项相关回归通过。
- 再次生成候选 `20261212-103134-0da242`，886 项清单不含密钥与数据库，目标源码哈希一致。受管切换到 run `62c2bc98ddf444aab83b479830009aa6`，最终 `running`、本机 ready、server/tunnel 重启数 0；本机和公网 `/api/ready` 均 200，Neo4j 7474 为 200。**最终上线版本为该候选**；上一候选 `20261212-102406-07b29c` 可作为最近代码回退点。
