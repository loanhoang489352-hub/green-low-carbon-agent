# 本机公网 HTTPS 入口

## 实际结构

公网访客 → Cloudflare HTTPS → 本机 cloudflared → `127.0.0.1:8001`。

- 开发：原 `GreenAgent` 服务、端口 8000、`.env`、`data-dev/`。
- 公网内测：独立 Python 进程、端口 8001、`.env.prod`、`data-prod/`。
- 公网运行代码：`.public-run/releases/<版本>/`，包含 src/web/config/plugins/knowledge_base 的代码与知识副本，带 SHA256 清单。修改工作区不会直接改该副本；发布时才复制新版本。
- 现阶段复用本机 `.venv`，因此升级该虚拟环境的依赖会同时影响两个环境。部署回滚仅回滚代码，不回滚数据库；数据库升级应先备份。
- 首次生产配置只继承必要的提供商/地图/Jev 配置，排除占位符、mock、开发主密钥；账号、画像、个人 Key、对话和会话不复制。

## Codex / PowerShell 控制

在 `D:\green-agent` 执行：

```powershell
.\.venv\Scripts\python.exe scripts\public_server.py prepare
.\.venv\Scripts\python.exe scripts\public_server.py start
.\.venv\Scripts\python.exe scripts\public_server.py status
.\.venv\Scripts\python.exe scripts\public_server.py stop
# 测试完成后主动发布工作区版本：停止公网、创建副本、再启动
.\.venv\Scripts\python.exe scripts\public_server.py deploy
```

双击 `scripts/start_public.bat` / `stop_public.bat` 也使用同一管理器。它只管理自己启动的进程，校验 PID 创建时间与程序路径；8001 被其他进程占用时拒绝启动，不会杀占用端口的进程，也不会停止开发 GreenAgent 服务。

网址在 `.public-run/public-url.txt`；状态在 `.public-run/state.json`。只有 cloudflared 的回环 `/ready` 返回 200，管理器才将候选网址标为可分享入口。最终可用性还需要通过公网 HTTPS 请求验证。应用、隧道和 supervisor 日志在 `.public-run/`；应用审计/数据库在 `data-prod/`。所有这些目录和 `.env.prod` 均被 Git 忽略，不应作为公开附件。

## 用户登录与记录

公网账号库独立，原开发账号不会自动出现在公网。访客仍需邀请码注册、登录，在设置中配置自己可用的 LLM API Key。生产 `.env.prod` 沿用初次准备时的 `INVITE_CODE` 配置；后续开发配置改动不会自动覆盖生产配置。

线上记录位置：

- `data-prod/accounts.db`：账号、会话、个人 Key（加密）、`audit_log`。
- `data-prod/short_term.db`：近期消息和会话元数据。
- `data-prod/user_profiles.db`、`long_term_memory.db`：画像和长期记忆。
- `data-prod/reports/`：生成的报告。
- `data-prod/logs/`：应用日志。

开发者在本机读取这些记录；公网关闭全局反馈统计/他人评论查询、metrics、知识重载、政策写入、工具/插件管理、实验 ReAct 等内部接口。公网强制鉴权，不受开发兼容开关影响。报告保留“持随机链接可查看”的分享方式；分享报告链接前确认该报告确实是要共享的内容。

## 执行进度

Cloudflare Quick Tunnel 不支持 SSE。因此公网配置 `PUBLIC_CHAT_TRANSPORT=polling`，前端通过账号专属 job 每 1.5 秒拉取真实执行事件；开发仍默认 SSE。阶段耗时由服务器实际计时，页面更新有轮询间隔延迟。

每账号最多一个运行中的 job，整个实例最多八个；公网轮询模式关闭旧同步/SSE聊天执行入口，防止绕过并发限制。断线只继续 GET 原 job，不重新 POST 问题。完成结果在内存缓存十分钟，最多六十四个；重启后传输 job 失效，已完成对话仍由原持久化机制保存。发布/停止时应避开正在进行的问答，未完成任务可能中断。

公网实例仅绑定回环，显式信任 `127.0.0.1` 的代理头，优先校验 `CF-Connecting-IP`；开发实例默认不信任该头。审计记录任务开始/完成，不把每次轮询当作一次用户问答。

## 临时网址与固定网址

Quick Tunnel 无需账号/自有域名，启动产生随机 `trycloudflare.com` 网址。电脑睡眠、断网或隧道停止时访问受影响；重新启动隧道通常产生新网址。它没有可用性保证，不存在“固定 24 小时有效”的承诺。Cloudflare 终止浏览器 TLS 并代理请求，不能表述为第三方完全看不到明文。

长期固定网址需使用自己的域名和命名 Tunnel，配置实际域名、Cloudflare 账号与私有凭据后再切换。没有配置这几项时，不能声称已有固定正式域名。不要把域名购买或账号创建当作本脚本已经完成的动作。

## 网络诊断

默认隧道使用 auto。`.public-run/network.json` 可仅为该公网进程配置 `{"protocol":"quic"}`、`{"protocol":"http2"}` 或 `{"protocol":"auto"}`；QUIC 使用出站 UDP 7844，HTTP/2 使用 TCP 7844。不要通过关闭 TLS 验证解决连接错误。

2026-10-09 本机曾出现 FlClash 全局 TUN / fake-ip 将边缘域名解析为 `198.18.x.x`，同时真实 Cloudflare IPv4 的 TCP 7844 TLS 握手 EOF。官方 2026.10.0 二进制经发行哈希与数字签名校验后，改用 QUIC 成功，未修改全局代理、系统 DNS、路由或 hosts。本机已保存 protocol=quic。取得候选网址、TCP connect 成功、应用本机 ready=200 均不能证明隧道公网可用。需检查真实边缘连接与公网 HTTP 响应。

官方资料：[Quick Tunnel 限制](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)、[端口与边缘地址](https://developers.cloudflare.com/tunnel/configuration/)、[命名 Tunnel 设置](https://developers.cloudflare.com/tunnel/get-started/)。
