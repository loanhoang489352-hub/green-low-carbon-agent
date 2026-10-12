# 公网 HTTPS 部署说明

完整说明见 [PUBLIC_HTTPS.md](../PUBLIC_HTTPS.md)。

当前管理器为 scripts/public_server.py，使用 .env.prod、data-prod/、回环端口 8001，与开发服务 8000 隔离。start_public.bat / stop_public.bat 已调用此管理器，只管理自己的进程。

```powershell
cd D:\green-agent
.\.venv\Scripts\python.exe scripts\public_server.py start
.\.venv\Scripts\python.exe scripts\public_server.py status
.\.venv\Scripts\python.exe scripts\public_server.py stop
```

状态 running 且公网 HTTPS 访问验证通过后可发送网址。网址文件为 .public-run/public-url.txt；连接前的候选网址不能作为可用入口。

Cloudflare 临时网址无固定有效时长或可用性承诺，重启可能换网址；固定域名需命名 Tunnel 和实际域名配置。Quick Tunnel 不支持 SSE，现使用 HTTP 轮询读取真实执行事件。Cloudflare 终止浏览器 TLS，不能宣称代理完全看不到明文。

旧说明中的硬编码目录、终止全部 Python/Cloudflared、暴露开发端口、无需邀请码/个人 Key、固定 24 小时有效及无域名自动获得稳定 cfargotunnel 地址等内容已移除。

官方依据：[Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)、[设置命名 Tunnel](https://developers.cloudflare.com/tunnel/get-started/)。
