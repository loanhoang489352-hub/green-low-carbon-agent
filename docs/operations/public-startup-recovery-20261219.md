# 公网站点开场白屏排查、修复与复测

2026-12-19，承接[本轮设计](../design/public-startup-recovery-20261219.md)与[上一版实施](memory-continuity-delivery-20261219.md)。用户反馈 greenagent.top 白屏、持续转圈。全部时间取本机 UTC+8。浏览器使用全新匿名 Edge 上下文，填入合成内容后关闭，不发送消息。

## 原因

基线 20261219-033404-e78311 的服务、端口、受管进程和隧道在运行。本机 curl 首页约 49 ms。公网一次请求的记忆脚本虽然状态为 200，但 14 秒只传回 4,725 字节就超时。默认网络浏览器有一次 ERR_CONNECTION_CLOSED。另一条独立直连浏览器路径收到首页 200 后，导航开始第 50.7 秒仍在第三个脚本，没有首屏绘制和输入框。脚本在 head 同步执行，首屏要等上游样式及脚本。独立模拟挂起一个脚本即可复现无 body，排除了“后端健康就能正常打开”的推断。上次上线只核对了公网状态、文件和夹具，漏测慢速公网首次渲染。

## 已改及验证

- 在 `src/server/startup_assets.py` 按固定格式将本版本 16 个脚本、7 份样式嵌入公共模板。禁止请求参数决定路径，处理脚本中的闭合标签，支持 gzip 和 ETag 重新验证，不将任何账号数据打包。服务端 HTML 837,290 字节，gzip 208,258 字节。保留原模块 URL。系统路由应用新响应，API 和鉴权策略不变。
- `web/index.html` 将十个原本同步阻塞解析的脚本移到主界面标记后，保留 i18n 和模块相对顺序。大图延迟加载、低优先级，正文部分已到达但启动滞后时提供重新加载入口。启动脚本完全到达前即使看到输入框也不能推断已可发送。
- `python scripts/publish_startup_fix_20261219.py build` 限定三项文件，冻结候选与隔离镜像逐文件复核。副本及预改备份在 `.dev-run/startup-fix-1219`。使用生产同款虚拟环境，隔离 DATA_DIR、空 ENV_FILE、模型模拟、Jev 关闭、HF 离线执行 `python -m pytest tests/test_startup_assets_20261219.py tests/test_memory_session_link_20261219.py tests/test_p6l_web_i18n.py tests/test_chat_experience_asset.py tests/test_p6s24_leaflet_polyline.py tests/test_travel_report_assets_20261115.py tests/test_behavior_assets_20261115.py -q --tb=short`。74 通过。保留两个旧失败，分别为翻译悬浮按钮固定位置和旧出行报告脚本版本断言。上一版相同测试去掉两个新增用例为 72 通过，同样两处失败，未修改旧断言。[测试门禁](../research/public-startup-recovery-20261219/checks.json)。
- `node tests/public_startup_20261219.cjs` 只返回冻结的首页，刻意挂起图片和所有 API，四宽 1440/1280/390/360 均能输入、发送按钮可见、零额外 JS/CSS 请求、零页面异常、无横向溢出。单次夹具 load 分别为 527/614/648/571 ms，非公网指标。另跑 memory_continuity_ui_20261219、codex_stream_ui_20261217、staged_ux_studio_ui_20261218 三个 cjs 通过。

## 发布与真实浏览器

`python scripts/publish_startup_fix_20261219.py apply` 经无活动流、受管身份、SHA、备份和二次预检切换至 `20261219-043353-fce408`，清单 `c498d29ff2844703bbe1eac996d9f60c597a9d5b955e60bbb148e7c4011c3d1a`。664 个文件，661 个非目标文件未变。24 个业务库在线热备到 `data-prod/.maintenance-backups/pre-memory-20261219-043353-fce408`，quick_check 通过。运行标识 `e50b1f73b5c44ec0970e9ca8d508f395`。未改 DNS、命名隧道、系统代理、模型、生产会话及记忆。通过 `python scripts/publish_startup_fix_20261219.py verify`，两端 22 项通过，服务和隧道复测时无重启。[发布回执](../research/public-startup-recovery-20261219/published.json)和[核验明细](../research/public-startup-recovery-20261219/verification.json)。

在 `.dev-run/startup-fix-1219` 以 node 运行 live.cjs、mobile-public.cjs、last.cjs，均为新浏览器、无请求替身。秒数从导航开始计算。验证函数就绪、加载提示退出、可输入、发送按钮可见和响应内容 SHA，未调用真人账号。

| 网络与视口 | 输入框可见 | 可实际输入 | 结果 |
| --- | ---: | ---: | --- |
| [本机 1280](../research/public-startup-recovery-20261219/browser-live.json) | 1.075 s | 1.355 s | 通过 |
| [默认公网 1280](../research/public-startup-recovery-20261219/browser-live.json) | 2.610 s | 3.491 s | 通过 |
| [默认公网 390](../research/public-startup-recovery-20261219/mobile-public.json) | 2.711 s | 3.078 s | 通过 |
| [默认公网 1280 重试](../research/public-startup-recovery-20261219/last.json) | 2.534 s | 2.879 s | 通过 |

默认公网三次均无额外脚本、样式请求及页面异常，HTML 散列与候选匹配。该结果仅覆盖这台主机的当前网络和匿名首屏。关掉测试页后，冷启动中的统计接口回包曾遇到 ConnectionAbortedError，未阻塞页面。

**限制及后续** 独立 Edge 进程临时绕过系统代理，在[首次](../research/public-startup-recovery-20261219/browser-live.json)、[两种直连配置](../research/public-startup-recovery-20261219/direct.json)及[再测](../research/public-startup-recovery-20261219/directmore.json)共四次中，三次等待脚本就绪超过 60 秒，其中一次明确为 ERR_HTTP2_PING_FAILED。另一次可以输入但多了一个外部脚本请求且 HTML SHA 不同，来源未确定。未将该次认定为完整性通过。仍需不同网络的链路复核，不能把这些直连问题归因于服务端隧道协议。上述改动无法补救 HTML 连接本身被中途切断。可在服务主机用 http://127.0.0.1:8001/ 访问，登录状态按浏览器来源分开。

回退仅在指针仍为本版且无活跃任务时用 `python scripts/publish_startup_fix_20261219.py rollback`，复核上一版指针和实际可达性。保留任何新写入，不覆盖生产库。
