# 领域行动、铁路接驳与容量验证 · 2026-12-13

依据 [设计和验证方案](../design/domain-actions-20261213.md)。基线 20261213-011015-449ebe，数据源为 2026-12-13 本机工作区、冻结清单、隔离实验和既有高德 Web 服务接口，未取用真实用户聊天或位置。管家维持暂停。

## 改动和证据

- 既有候选生成加入可选 compare_by，有序选择 1–3 个已注册的只读比较操作。用户紧凑风格优先，碳排、时间和换乘校验由程序保证。模型无权提供工具参数、改站或放行报告。若目标重合，追加票价、步行或替代走法比较，仍缺失就如实只给一组。替代走法只允许单段真实替换，额外时间上限为 20 分钟或原段时长 35% 两者中较大者。票价目标只比较跨城已知票价，不代表全程预算。不同气体口径不相加。家庭节能原有行动排序校验纳入调度记录。没有增加一次独立领域规划模型请求，提示与输出会略变长。
- 实测高德公共车站返回空格分隔坐标。原解析只认逗号。新增两种格式的严格校验，匹配行政区码，距住宿超过 50 公里不使用。缺坐标才查同城唯一铁路站 POI，仍受既有预算限制。单独探针曾将到达数据直接传给需要行程封装的函数，这个布尔值不作为验证证据。按正确封装实际执行 transfers 已核实铁路接驳。到站接驳不计入可能重叠的城市到达段。
- 同一组提醒保留用户选择和优先级，比较关闭图谱主题排序与开启时的前四项，单列顺序和入选变化。不证明图谱因果改善推荐质量，也不对候选内容做二次模型生成。
- 同轮复用事件写入、运行步骤及只读取消检查连接，禁止跨任务复用。每次检查看最新提交，不缓存取消状态。运行阶段与事件在同一事务，提交后推送。修复排队取消后账号短时仍占用和推送异常覆盖完成结果。Web 启动尝试启用本地对话库 WAL，保持原有同步策略。

## 复测命令和结果

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py tests/test_central_loop_20261213.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py tests/test_turn_runtime_20261213.py tests/test_http_entry_closure_loop65.py tests/test_chat_polling.py tests/test_session_state_20261212.py tests/test_structured_memory_and_obsidian_sync_20261211.py tests/test_structured_itinerary_loop6.py tests/test_stream_atomic_delta_20261115.py tests/test_stream_runs.py tests/test_chat_concurrency.py tests/test_durable_run_cancellation_loop34.py tests/test_durable_wait_cancellation_loop36.py tests/test_admission_cancellation_loop41.py tests/test_command_terminal_atomic_loop64.py tests/test_domain_actions_20261213.py
.\.venv\Scripts\python.exe -X utf8 scripts\benchmark_react_200.py
node tests/choice_first_ui.cjs
node tests/travel_report_final_gate_20261211.cjs
```

702 项定向通过，24 条警告，132.71 秒。中途 689 项中有 5 项旧夹具不符合当前问卷、待选状态或前端脚本计数。取消夹具补充了起始条件以触发真实的模型和地图等待，保留原取消断言。701 项中暴露一次排队取消与容量释放竞态，修复并新增发布失败注入。无头 Edge 通过四宽度候选及报告门禁检查。

## 200 请求隔离实验

同一台机器、同一合成首轮缺参任务、独立 SQLite、真实 GreenAgent 和持久 Run，使用规则识别、不开向量检索、阻止网络请求。预热后先排入 200 个独立账号任务再一起放行，8 个 worker。检查完成状态、200 个唯一会话、应进入表单及拒绝跨账号查询。使用墙钟计时，所有阶段各一次记录，存在后台负载和文件系统差异。首次隔离保护将 file URI 错当成本地相对路径，已修复并加预热检查，未计入基线。

| 配置 | 受理总时长 | 放行后 P50 | 放行后 P95 | 放行后 P99 | 执行 P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 升级前 | 1.519 s | 46.280 s | 86.569 s | 89.878 s | 3.734 s |
| 事件事务优化 | 3.726 s | 39.891 s | 74.472 s | 76.663 s | 5.190 s |
| 再复用取消检查连接 | 4.147 s | 37.564 s | 79.074 s | 80.912 s | 5.576 s |
| WAL 和步骤连接 | 3.551 s | 21.754 s | 42.537 s | 44.173 s | 2.317 s |
| 最终独立复测 | 4.076 s | 22.200 s | 38.786 s | 39.804 s | 1.734 s |

各次均 200/200 正确停等。最终放行后 P95 比基线下降 55.2%，排队 P95 37.666 秒。受理总耗时反而增加，仍需专项剖析。结果不外推至公网 HTTP、200 并行推理或完整路线吞吐。

## 生产前检查

19 个 SQLite 库逐一在线 backup 和 quick_check 通过，目录 .public-run/backups/pre-domain-actions-20261213。受管发布命令为 `.\.venv\Scripts\python.exe scripts\public_server.py deploy --ready-timeout 150`。可回退至 20261213-011015-449ebe，保留新会话，旧代码可读取 WAL。

## 第一次发布及冷启动修复

20261213-014032-2abca2 冻结的 12 项差异与工作区、清单三方 SHA-256 一致。公网和本地首页、就绪均 200，移动地图检查通过，对话库为 WAL。但新账号首次登录在模型冷启动时等待超过 120 秒，服务端在客户端断开后才写回。该测试账号在配置模型前退出，已按精确注册、登录时间与测试账号格式复核，软停用 1 个账号并撤销 1 个会话。第二次发布前备份至 .public-run/backups/pre-domain-actions-20261213-r2，19 库 quick_check 均通过。

脚本入口使用同一个 main 模块，避免后台预热和 HTTP 分别创建实例。注册默认画像提取至 user_profile/registration.py，首次登录直接建档，账号库事务复查绑定，身份不一致或建档异常拒绝登录并撤销会话。两库独立，极端故障可能留下未绑定的画像。测试账号清理兼容登录响应超时。Windows 入口改用原位设置编码，仅脚本启动切换工作目录。

扩展首次验证出现 1 项失败、23 个输出捕获异常，修复控制台流后剩 2 项旧鉴权用例因导入本地 .env 要求邀请码而未注册。使用独立临时 DATA_DIR 与空 ENV_FILE 运行登录及鉴权 29 项通过。生产注册策略未改。复测在原命令后加 tests/test_login_warmup_20261213.py、tests/test_http_before_warmup_20261115.py、tests/test_auth_e2e.py、tests/test_e2e_real_auth.py。

真实验收用全局 Playwright 和无头 Edge，执行 node tests/real_account_travel_e2e_20261212.cjs。TRAVEL_E2E_URL 指向本机 8001，TRAVEL_PUBLIC_UI=1。COLD_LOGIN_ONLY=1 为本地登录校验，DOMAINS_PUBLIC_UI=1 为公网知识与节能，省略两项为公网跨城。账号本机注册与配置，公网再次登录，结束后注销、撤销会话、删除临时账号密钥。测试产生的业务记录保留，不记录用户原文和密钥。另执行 node tests/itinerary_public_smoke_20261208.cjs。

## 015356 公网验收

隔离定向套件 759 项通过，24 条警告，90.43 秒。20261213-015356-9ec7a1 相对起点 17 个文件差异，全部哈希匹配。服务和隧道均无重启。首次登录 273 毫秒，校验会话后预热尚未结束。应用入口与智能体只初始化一次。移动地图、静态资源 SHA、首页、就绪均通过。

- 两个独立临时账号的公网测试通过，均已清理。移动跨城 9 轮，未重问出发点。前三轮问卷，随后逐项确认 4 个地点及住宿，住宿子任务找到候选，末轮才交付报告。跨城和 3 段接驳均通过，含到站接驳。执行详情可展开。紧凑风格固定少换乘，模型选择碳排和时长，碳排缺少可比数据，时间结果去重，追加跨城票价后得到 2 组。图谱累计命中 2 次，前四条提醒入选及顺序均未改变。价格由测试录入，未验房态。
- 通用问答由模型选择额外取证，知识库、Wiki、图谱均返回完成。家庭节能运行 energy.review，行动排序被采用，3 项均有来源，校验 complete，移动内嵌报告可读，鉴权 HTML 200。仅验证两个独立问题，不代表答案正确率或相对规则策略的质量增益。

启动后约 90 秒时仍在加载默认嵌入器。独立本地缓存探针导入与加载 15.98 秒，修改后真实 encode 1 条合成文本共 17.78 秒，384 维，未走简化回退。仅默认模型完整快照优先，GREEN_AGENT_REFRESH_EMBEDDER=1 可让下一次启动走原始解析路径。其他模型或缓存不完整沿用原加载逻辑。

## 检索预热与短笔记索引

追加 tests/test_p5h_kb_rag.py 与 tests/test_knowledge_sync_strategy.py 后首次 798 项通过，1 项失败。异步重建两篇短笔记超过 10 秒，实测首次导入 langchain_text_splitters 即需 15.10 秒。已对短且规范的单标题笔记直接生成同字段、正文和 ID，多级、长文、缩进、分段、代码等仍使用原组件。独立复测原异步限时用例及 9 项登录、缓存、分段对照，10 项通过，含对原 H1、H2、H3 组件的逐字段比对。每日知识和政策任务正常结束。第三次发布前在线备份保存至 .public-run/backups/pre-domain-actions-20261213-r3，19 库 quick_check 均通过。预检相对 015356 只有 rag/embedder.py 与 rag/rag_engine.py 两项变化。

最终组合复测使用以下隔离命令，异步重建先于对照测试运行，避免提前导入组件。

```powershell
$env:ENV_FILE='.public-run/isolated-no-env'; $env:DATA_DIR=(Join-Path (Get-Location) ('.public-run/auth-check-'+[guid]::NewGuid())); .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-$([guid]::NewGuid()) tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py tests/test_trip_strategies.py tests/test_travel_report_assets_20261115.py tests/test_central_loop_20261213.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_run_context_20261101.py tests/test_run_journal_loop5.py tests/test_turn_runtime_20261213.py tests/test_http_entry_closure_loop65.py tests/test_chat_polling.py tests/test_session_state_20261212.py tests/test_structured_memory_and_obsidian_sync_20261211.py tests/test_structured_itinerary_loop6.py tests/test_stream_atomic_delta_20261115.py tests/test_stream_runs.py tests/test_chat_concurrency.py tests/test_durable_run_cancellation_loop34.py tests/test_durable_wait_cancellation_loop36.py tests/test_admission_cancellation_loop41.py tests/test_command_terminal_atomic_loop64.py tests/test_domain_actions_20261213.py tests/test_http_before_warmup_20261115.py tests/test_auth_e2e.py tests/test_e2e_real_auth.py tests/test_p5h_kb_rag.py tests/test_knowledge_sync_strategy.py tests/test_login_warmup_20261213.py
```

## 最终上线

802 项通过，25 条警告，104.73 秒。受管部署 20261213-020447-a57a17，相对 011015 的 19 项变更逐个重新计算 SHA-256，与工作区、冻结清单一致，无移除文件。预热仍在进行时，临时账号首次登录 626 毫秒，身份比对及清理成功。从 supervisor started_at 到观测到完整初始化约 72 秒，包含进程启动及其他依赖，不与单独编码探针直接比较。实际命中本地模型快照，384 维，907 个向量索引块与 BM25。隧道握手曾有 QUIC 超时，后恢复 running。公网及本机就绪、首页均 200，前端资源哈希、地图聚焦、未匹配地图入口与页面异常检查通过。可回退至 015356。Codex 管家定时自动化无修改，服务内置周期巡检一直独立运行。


最终版本再跑 2 个临时账号，公网 11 轮全部完成。跨城 9 轮复现 015356 的确认、模型选项及报告门禁，2 组去重结果、3 段核验接驳含铁路，图谱 2 次命中对前四项排序和入选均无变化，碳排跨口径无法比较。知识问答模型参与取证，知识文档、图谱和 Wiki 均完成。节能 3/3 项有来源，模型排序生效，验证 complete，预览及 HTML 200。进程初始化 1 次，服务与隧道重启均为 0。自本轮首次冷启动验收以来共 7 个隔离测试账号，仍启用 0 个、有效会话 0 个。

后续优先检查同口径分段碳因子及数据覆盖，独立留出任务评估图谱与模型取证的增益，分析请求受理总时长回升、排队和完整启动耗时。真实公网同时使用 200 人的吞吐与模型额度尚未验证。
