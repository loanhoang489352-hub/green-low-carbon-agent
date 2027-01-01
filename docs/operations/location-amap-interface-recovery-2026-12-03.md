# 当前位置地址解析恢复：实施、失败与上线记录

日期：2026-12-02 至 12-03（Asia/Shanghai）。先行[设计与中途修订](../design/location-amap-interface-recovery-2026-12-02.md)。研究留痕只用公开北京地标的合成坐标，不收集或保存用户真实坐标、密钥、原始对话和具体地址。

## 首个偏差与诊断

浏览器已经得到设备坐标，但服务端高德 WGS84→GCJ02 转换失败，免费反查仅返回区级文本。现行生产配置固定 `AMAP_INTERFACE_INDEX=17`，实际已连接 WLAN 的 IPv4 编号为 18；旧编号 `IP_UNICAST_IF` 报 `WinError 10022`。生产本机 `/api/location/resolve` 对公开地标返回 HTTP 200，但 `coordinate_system=wgs84`、`provider_code=PROVIDER_UNAVAILABLE`、免费反查警告。用 18 作只读公开地标高德探测，转换和反查均 `status=1/infocode=10000`，带地址文本。故障在浏览器取得坐标之后、服务端坐标转换之前；区域级免费反查不能替代精确路线起点。

## 第一次候选与失败

首次方案用 `AMAP_INTERFACE_ALIAS=WLAN` 替代旧索引，并在请求时通过 PowerShell `Get-NetIPInterface` 解析别名、缓存 60 秒。候选 69 项离线测试通过；正常权限下的独立子进程公开地标转换与反查成功。限定发布前核对运行身份、832 项 manifest、官网 ready 200、无在途 stream；私有备份 17 个生产 SQLite 库及原源文件、manifest 和 `.env.prod`。只发布 `src/utils/amap_http.py` 和生产配置，受管应用重载，脚本报告 `published`、回退 0。

**上线功能核验失败**：本机和官网合成地标请求均仍返回 WGS84、`COORDINATE_CONVERSION_FAILED/PROVIDER_UNAVAILABLE`；单独本机请求约 9.43 秒仍失败。相同 `child_environment()` 的独立子进程解析别名 18 用时约 1.22 秒，高德转换 `status=1` 用时约 1.11 秒。现有服务日志没有暴露足够的安全诊断，无法确认 HTTP 工作线程内具体失败点；不能把这次发布记为修复成功。失败期间服务仍运行且保留免费反查兜底。首次源 SHA：原 `ae7feb5b9befd97dc5cb80e293ce4bc1f774f07c3ea4f551458000f2a5a87671`，首候选 `4a13a2e9aeb3c8634ecefda7934ace6b11e7dacdb7d7b209d1fc8450b5dcc85f`。

## 修订、测试与最终发布

查阅 2026-12-03 的 Microsoft IP Helper 官方文档（链接见设计）后，用 `ConvertInterfaceAliasToLuid`→`ConvertInterfaceLuidToIndex` 直接从 WLAN 别名取当前编号；`NET_LUID` 用 64 位、索引用 32 位，API 错误/零索引失败关闭。移除 PowerShell 子进程和索引缓存。保持高德固定域名、物理接口绑定、DNS 公开地址校验、TLS 验证及原有超时；未更改系统网络设置、前端或用户数据。当前本机原生两步 API 返回 18。

主要验证：

```powershell
.venv\Scripts\python.exe -m pytest tests/test_amap_egress_20261029.py tests/test_location_map_precision.py -q -p no:cacheprovider
.venv\Scripts\python.exe -B -X utf8 scripts\publish_location_interface.py preflight-second
.venv\Scripts\python.exe -B -X utf8 scripts\publish_location_interface.py apply-second
```

修订候选 70/70 项离线测试通过；同生产配置的独立候选进程使用公开地标完成转换与反查，均 `status=1/infocode=10000`。第二次限定发布前重新验证运行身份、832 项清单、831 个非目标 SHA 与首次原版回退基线；新备份 17 个生产 SQLite 库。发布仅覆盖 `src/utils/amap_http.py`，配置继续为别名；受管应用第二次重载成功。最终源 SHA256 `68485300f88afff33a0e741815bf4fdd7f4ed4db0feb65fb4da47f58c2b4c384`，832 文件全量哈希不匹配 0，从首次发布前基线比较仅此源文件变化，831 个非目标文件不变。两次生产库均只备份、未恢复，实际回退 0。

最终本机公开地标 HTTP 请求约 0.64 秒、官网约 3.31 秒：均返回 HTTP 200、`coordinate_system=gcj02`、错误码和警告为空、带地址文本、`stored=false`。本机和官网 `/api/ready`、`/api/health` 均 HTTP 200。受管 Run `994bfb7e1342493693f4cfd3c616eb4c` 保持 running；最终应用重启计数 2，隧道重启计数 2。后者在调查期间由监督器自行发生，不归因为本轮应用代码发布，也不声称隧道进程始终未变化。

私有备份位于 `data-prod/.maintenance-backups/location-interface-20261202/` 与 `location-interface-20261203-attempt2/`；不进入论文普通资料。非敏感发布记录在 `.dev-run/location-interface-20261202/publication.json`、`publication-attempt2.json`。回退时按 `scripts/publish_location_interface.py rollback-original` 恢复首次原版源、配置与 manifest，并受管重载；前提是 Run 身份、当前 832 项哈希和在途任务条件均满足，若不满足须先人工核对，不能强行覆盖。

## 限制与下一步

已验证公开地标的本机/公网 API 链路与区级以上地址文本返回，未验证该用户真实设备的坐标准确性、街道/门牌粒度，也未获取浏览器权限或真实出行路线。用户需在页面点击“更新当前位置”以取得修复后的解析结果；浏览器中旧的 WGS84 缓存最多保留 10 分钟。未来若 WLAN 别名被重命名或物理出口本身故障，接口仍会明确失败，不会将未经转换的 WGS84 冒充 GCJ02。
