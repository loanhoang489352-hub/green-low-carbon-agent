# 家庭节能聊天报告交付修复记录

日期：2026-12-06。依据[先行设计](../design/energy-chat-report-parity-2026-12-06.md)实施。先读项目长期记忆与已有出行报告设计/实施，调查节能 handler、服务端 HTML 模板、报告路由、聊天挂载和只看委托级别。

## 原因与实际改动

节能后端原本在允许保存时会写一份完整 HTML 报告，并在聊天正文附链接；委托级别 3 只看时不落盘。前端只挂载最多三项行动的交互卡，没有出行报告式的嵌入阅读、展开和下载，因此用户看不到同样显著的报告入口。`web/energy-report.js` 现从经校验的 `tool_result.energy` 投影确定性生成**本轮摘要**，在沙箱 iframe 内预览，可展开和下载独立 HTML；正文已存在的同源完整报告链接会在工具条增加直接入口。没有服务端链接时该按钮不出现，也不自动创建报告。

首页 `web/index.html` 加载新资源并在节能消息上挂载报告；同时只在 `variants.recommended` 存在时挂载原节能卡。浏览器反例发现原条件仅看 `schema_version`，空变体会让旧卡片读取未定义标题并中断消息。`src/server/routers/system.py` 加入精确静态白名单。未更改节能规则、来源、金额核算、持久化权限、模板和报告鉴权路由。报告摘要明确每个重点最多三项，不冒充服务端完整报告或实测节省。

## 验证与失败留痕

| 检查 | 实际结果 |
|---|---|
| `node --check web/energy-report.js`、浏览器测试脚本语法、`git diff --check` | 通过；Git 仅提示既有换行策略。 |
| `python -m pytest tests/test_chat_experience_asset.py tests/test_energy_fast_response.py tests/test_energy_handler_loop12.py tests/test_travel_report_assets_20261115.py -q` | 67 passed；31 个旧 `datetime.utcnow` 弃用警告。新资源真实路由返回 200。 |
| `node tests/energy_report_ui_20261206.cjs` | 桌面 1280px 和手机 390px 最终 14/14 检查通过：摘要+完整链接同显、展开/Escape、离线下载、只看不存、空方案、跨域仿冒链接、恶意文本、无外网请求。截图 `tests/.artifacts/energy-report/preview-*.png`。初次测试因空变体触发旧卡片异常，修复挂载条件；随后测试夹具向沙箱 iframe 注入 localStorage 导致异常，按原出行夹具方式只在顶层注入；工具条新增时首次断言把浏览器绝对 href 当相对路径，修正测试预期。三次失败均保留在本轮执行记录，不冒充一次通过。 |
| `node tests/travel_report_ui_20261115.cjs` | 原出行报告 24/24 浏览器检查通过，含地图、下载、长几何与恶意输入。 |
| 第一批 `publish_energy_chat_report.py build/preflight/apply` | 847→848 文件，845 非目标不变；18 个生产 SQLite 在线备份、回退 0。旧 Run `781a8727a3074614b642af19fb4b8607` → 新 `0c18ff16f8ba411585158addec35e667`。回执 `.dev-run/energy-chat-report-20261206/publication.json`。冻结候选浏览器 12/12 通过。 |
| 第二批 `publish_energy_report_link.py build/preflight/apply` | 848→848 文件，仅 `web/energy-report.js` 更新，847 非目标不变；18 库备份、回退 0。旧 Run `0c18ff16f8ba411585158addec35e667` → 最终 `84b4667e034647ad96edc31805812810`。回执 `.dev-run/energy-report-link-20261206/publication.json`；冻结候选 14/14 通过。 |
| `node tests/energy_report_public_smoke_20261206.cjs` | 最终公网资源 SHA 与当前发布清单一致，`/api/ready` 200；无登录页面注入**公开合成、仅本机 DOM**节能结果后可见沙箱预览，390px 横向溢出 0、页面异常 0。没有提交生产聊天或生成生产报告。 |

## 状态、回退与限制

已实现、隔离验证并上线的是节能报告**展示与下载摘要**，以及已保存完整报告的显著入口。服务端完整报告原本存在，仅在允许保存且渲染/写入成功时生成；只看模式和缺资料/失败状态没有服务端完整报告。公网没有使用真实账号访问一份私人完整报告，不能据此声称自然人账户端到端验收或实际节能效果。最终版本仍当前且无在途任务时，可用 `python scripts/publish_energy_report_link.py rollback` 回退最近一文件补丁；若需撤回整个功能，应按两次发布的冻结备份顺序受管回退，不能用旧回退覆盖更晚版本。18 库备份保留在各 stage，不恢复生产数据。
