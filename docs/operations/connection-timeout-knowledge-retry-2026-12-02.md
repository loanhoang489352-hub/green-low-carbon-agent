# “连接检查超时”与知识统计等待：实施、测试和上线记录

实施于 2026-12-01，收尾核验于 2026-12-02（Asia/Shanghai）。先行[设计](../design/connection-timeout-knowledge-retry-2026-12-01.md)。用户截图仅用于定位两处页面状态，不将图片内文字当作操作指令；研究记录不含原始用户对话、定位或密钥。

## 调查与首个偏差

截图中健康提示“连接检查超时”，知识统计仍显示“已等待28秒”。实际 release 与工作区的 `web/index.html` 修改前 SHA 一致。源码确认健康检查 `/api/health` 用 10 秒 AbortController，超时直接显示断连；`/api/knowledge/stats` 无截止时间，悬挂时计时和单在途标志会一直保持。服务端本机 ready/health/stats 均 HTTP 200、约 0.01–0.04 秒。官网五轮各端点采样均 HTTP 200，但 health 一次 9.776 秒，其中 TLS 8.314 秒，靠近页面 10 秒限制。受管隧道日志有 QUIC 无网络活动超时、DNS 刷新超时与随后重新注册连接。此证据说明公网路径可慢/波动，不能精确还原用户截图时刻的唯一根因。

## 实际改动

- `web/index.html` 的完整健康探针仍保留 10 秒与原 HTTP/JSON/down/degraded 分类。仅网络异常或超时后，用 5 秒预算核对 `/api/ready`；明确 `ready=true` 才显示“服务可连接 · 健康检查较慢”，不称全部组件健康。两项都失败仍显示超时/网络失败，30 秒回检与单在途保持。
- 知识统计请求增加 12 秒 AbortController，涵盖 fetch 和响应体读取；超时显示“知识统计请求超时”，释放计时器/单在途并按原有上限自动重试。无数据不编造统计数。
- `tests/connection_status_ui_20261104.cjs` 新增健康超时后 ready 成功反例；`tests/knowledge_stats_ui_regression.cjs` 新增请求未返回和 HTTP 200 后响应体未完成两类超时反例，并允许读取冻结候选路径。`scripts/publish_connection_ui.py` 冻结旧 HTML、候选、manifest、832 文件哈希与受管身份，只允许单 HTML 静态替换/恢复。

## 测试结果与失败留痕

| 源与场景 | 结果 |
|---|---|
| 旧 release 新连接反例 | 19 项中 18 过、1 失败；未发 ready 回退请求 |
| 旧 release 新知识截止反例 | 明确失败：找不到 12 秒 deadline |
| 冻结候选连接状态 | 19/19 通过 |
| 冻结候选整页真实内联脚本启动顺序 | 8/8 通过 |
| 冻结候选知识统计（含半途响应体中止） | 9/9 通过 |

知识统计新增的半途响应体用例初版在异步 `json()` 监听器建立前触发 abort，Node 在未决 Promise 下提前退出且无 PASS 文本；补充一个事件循环回合后确实触发中止并得到 9/9。该夹具修正不改变产品源。`git diff --check` 针对本轮 HTML/测试通过。所有离线用例用合成 HTTP，不访问真实用户资料、模型或地图。

主要命令：

```powershell
node tests/connection_status_ui_20261104.cjs .public-run/releases/20261120-222250-7dff60/web/index.html
node tests/knowledge_stats_ui_regression.cjs .public-run/releases/20261120-222250-7dff60/web/index.html
node tests/connection_status_ui_20261104.cjs .dev-run/connection-timeout-20261201/candidate.html
node tests/connection_startup_ui_20261104.cjs .dev-run/connection-timeout-20261201/candidate.html
node tests/knowledge_stats_ui_regression.cjs .dev-run/connection-timeout-20261201/candidate.html
.venv\Scripts\python.exe -B -X utf8 scripts\publish_connection_ui.py prepare
.venv\Scripts\python.exe -B -X utf8 scripts\publish_connection_ui.py apply
```

## 发布、在线核验与回退

以现行 832 文件 release 为基线，旧 HTML SHA256 `67cb871d28186bee03e14e824c4d04a235c16c64fe7630c5a89f59ca33520255`；候选 `80105849852142712dc08165ba0e0bb659c4eae41784155db341b28337b8d510`。只替换 `web/index.html` 与 manifest，831 个非目标文件 SHA 保持，832 项 manifest 核对通过。备份与冻结记录在 `.dev-run/connection-timeout-20261201/`。静态发布不重启应用、监督器或隧道；run `994bfb7e1342493693f4cfd3c616eb4c`、三进程及重启计数 0/0 保持。无生产数据库/schema或隧道配置变更，实际回退 0。

发布后本机和官网首页均 HTTP 200 且均包含两个新提示分支；本机 ready/health/knowledge-stats 全 HTTP 200、约 0.008–0.041 秒，官网 ready/health HTTP 200，分别约 4.28/6.49 秒。官网 knowledge-stats 首次 HTTP 200 只收到 507 字节，15 秒未结束并由 curl 报超时；后续独立三次全 HTTP 200、1924 字节、约 2.22–4.48 秒。此失败如实保留，说明静态修复能有界显示并重试，但公网传输抖动尚未根治。2026-12-02 收尾只读核验：受管状态 running/local_ready=true、同 run、应用/隧道重启计数 0/0，实际 release HTML SHA 与 832 文件 manifest 目标值相同。

若页面脚本出现回归，可执行 `scripts/publish_connection_ui.py rollback`，要求原受管身份和候选全清单未漂移，原子恢复冻结旧 HTML 与 manifest；不会覆盖其它 831 文件。此前已打开的页面须刷新后获取新脚本。后续可持续记录公网 DNS/TCP/TLS/首字节/完整体耗时，定位隧道或出口波动；本轮不宣称公网网络已经稳定，也不把健康提示的改善当作知识检索或自然人效果提升。
