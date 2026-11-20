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

## 2026-10-12 固定域名故障排查

当前正式入口为 **https://greenagent.top/**，`.public-run/network.json` 使用 `mode=named`，隧道名称 `greenagent`。旧的 `aims-told-divorce-dance.trycloudflare.com` 是之前的 Quick Tunnel 入口，当前已不能访问。浏览器中已加载的旧页面仍可能显示缓存内容及“未连接”；应将首页和报告的域名换成 `greenagent.top`，保留报告路径。

本次确认应用并未停止：本地首页200、`/api/ready`返回 `ready:true`、Cloudflared就绪接口有1条有效连接，入口规则及Host回源均正常。不能仅根据备用边缘QUIC超时或 `stream canceled by remote` 就判断源站故障。

最终实测固定域名首页、`/api/ready`和已有报告均200；连续3次默认Windows curl就绪请求证书验证通过，浏览器首页显示“服务已连接”，原报告在固定域名下正常渲染。用户旧首页和报告标签页已切换至固定域名。

早期固定域名TLS失败随后恢复，当前证书有效；现有证据不足以将早期失败单独归因于证书未签发、ALPN或某个代理规则。本机FlClash启用全局TUN与fake-IP，曾有间歇连接超时；`198.18.*`是本机代理内部映射，并非域名应配置的公网IP。未为排障关闭TLS验证、关闭安全检查或全局更改代理。

后续检查应使用GET并设置常规浏览器User-Agent；本次Python urllib默认User-Agent曾收到Cloudflare1010，而浏览器和curl访问成功。需要区分本地就绪、隧道就绪与公网HTTPS实际可用，`status=running`本身不代表最后一项已验证。

### 同日晚间再次断线与实际修复

22:30:05（上海时间）最后一条QUIC连接超时断开。用户浏览器明确显示 **Cloudflare 1033**；本地应用仍200，但隧道`/ready`为503、`readyConnections=0`，连续公网请求为530/1033。因此这次故障已明确定位到隧道完全掉线，并非应用未启动或DNS尚未生效。

当前网络的HTTP2/TCP7844连接也失败，不能强制用HTTP2解决。已将`.public-run/network.json`及Cloudflared配置持久化为`protocol=auto`，并修正named tunnel忽略protocol配置的问题。重新连接后恢复两条QUIC连接。没有关闭证书验证、修改系统代理或改动域名/DNS。

管理器新增`TunnelWatchdog`：启动45秒宽限；健康隧道持续30秒没有有效连接时仅重建隧道；失败重试有30–60秒冷却，恢复后复位。隧道反复失败不再因累计超过3次而关闭健康应用。`state.json`记录`tunnel_recovery`，断连及等待重试期间不宣称公网running。

同时修复Windows安全停止句柄遗漏`PROCESS_SUSPEND_RESUME`权限的问题，清理失败也会发布failed状态和`cleanup_errors`，避免监督进程退出后状态仍显示running。使用独立隐藏临时进程实际验证权限修复，未操作其他进程。

新监督进程于 **22:53:19** 启用；继续使用原发布快照`20261012-213149-786235`及原`data-prod`数据库，未prepare/deploy工作区其他变更。70项命令、watchdog与进程管理回归通过。新实例公网就绪、首页及原报告200，用户报错标签页刷新后显示“服务已连接”，不再显示1033。

本机TUN网络仍可能波动，自动恢复是针对这次“进程活着但零连接”故障的保护，不代表网络已经获得持续可用保证。应用长期在线仍要求主机及外网连接持续可用。

23:00:02再次出现两条连接同时超时，watchdog在23:01:03自动重建隧道，23:01:05/11恢复连接，应用未重启；实际零连接窗口约62秒。此后公网就绪与原报告均200，用户也确认可以访问。这证明自动恢复已实际工作，同时说明底层网络间歇中断尚未根治。

用户决定目前继续在本机使用，后续再迁移云服务器。暂保留固定域名及自动恢复，不变更系统代理或物理路由；当前执行环境无管理员权限。后续迁云时应另行确认服务器、数据库与密钥迁移范围。
