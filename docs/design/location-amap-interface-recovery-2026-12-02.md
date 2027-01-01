# 当前位置地址解析恢复：网卡编号漂移

日期：2026-12-02 至 12-03（Asia/Shanghai）。状态：原生接口修订版已实现、已验证并限定上线；实际结果见[操作记录](../operations/location-amap-interface-recovery-2026-12-03.md)。

## 问题、证据与假设

- 页面已经取得浏览器坐标和约 94 米的设备精度，但服务端返回 `COORDINATE_CONVERSION_FAILED`，再用免费反查得到“海淀区”等区域文本。区域文本不是具体街道或可用于高德路线的 GCJ02 坐标。
- 使用公开北京地标的合成 WGS84 坐标，当前本机 `/api/location/resolve` 复现：HTTP 200、`coordinate_system=wgs84`、`provider_code=PROVIDER_UNAVAILABLE`、免费反查警告。没有使用或记录用户真实坐标。
- 生产环境配置 `AMAP_INTERFACE_INDEX=17`；当前连接的 WLAN IPv4 接口编号为 18。对编号 17 调用 `IP_UNICAST_IF` 报 `WinError 10022`。正常权限下，编号 18 的固定高德域名 DNS 查询成功；临时以 18 对公开地标查询，高德坐标转换和地址反查均 `status=1/infocode=10000`，且返回地址文本。这支持“网卡编号漂移导致原定向出口失效”，不证明真实用户位置的街道精度。
- 旧接口绑定源于 2026-10-29 的[出口修复](amap-egress-repair-2026-10-29.md)；该设计明确提示换网卡需重新核对索引。本次 WLAN 编号已变。

## 目标与范围

恢复浏览器坐标的 WGS84→GCJ02 转换与高德反向地理编码，使可用地址和坐标返回页面及出行工具；在网卡编号以后变化时自动读取固定 WLAN 别名。仅改固定高德 REST 定向出口及生产配置，不改系统路由、DNS、代理、地图 SDK、用户画像或数据库；不把密钥传给浏览器，也不把免费反查的区域文本冒充精确地址。

## 实施方案

1. 在 `utils/amap_http.py` 支持可选 `AMAP_INTERFACE_ALIAS`。配置别名时，以 Windows IP Helper 的 `ConvertInterfaceAliasToLuid` 和 `ConvertInterfaceLuidToIndex` 取得当前接口编号，不在请求中启动外部命令。API 失败或接口断连时保持失败关闭，不转向其他出口；每次请求重新解析别名，避免缓存旧编号。未配置别名时保留现有数字索引行为和测试合同。
2. 生产 `.env.prod` 将固定索引配置改为 `AMAP_INTERFACE_ALIAS=WLAN`；发布只包含该配置和 `amap_http.py`。服务端重启前对真实 release/Run、目标文件 SHA、配置及当前 WLAN 做基线核对，保存私有配置/文件/清单及数据备份；不发布共享工作区其他修改。
3. 保留原有验证 TLS、固定主机、DNS 公网地址校验、超时和响应限制。失败时仍保持 WGS84 与明确错误，不让路线误用未转换坐标。页面现有降级文案和免费反查仍作为上游故障时的兜底。

## 验证与回退

- 旧源/候选反例：数字 17 的绑定失败，动态别名 18 成功；别名缺失/断连/模糊/错误输出不得静默使用旧索引；无别名、非高德域名和非法目标保持原行为。运行相关单元测试与定位合同。
- 使用公开北京地标合成坐标完成本机及官网 `/api/location/resolve` 核验：HTTP 200、GCJ02、无错误码、带地址文本、`stored=false`；另查 ready/health、受管 Run 和目标 SHA。不得用真实个人位置做测试。
- 如验证失败，恢复发布前私有备份中的源文件、生产配置和 manifest，仅受管重启应用；不恢复/覆盖用户数据。记录失败、回退结果及剩余限制。

## 首次上线后的修订（2026-12-03，实施前补记）

最初采用 PowerShell `Get-NetIPInterface` 查询别名并缓存 60 秒。离线 69 项及相同生产环境的独立子进程公开地标验证均通过；限定上线（1 源文件、1 配置、17 库备份、应用重载）后，本机和官网的真实 HTTP 路径仍报 `PROVIDER_UNAVAILABLE`，单请求复验也失败。当前证据只支持“请求进程内该查询/出口仍失败”，不足以断言 PowerShell 具体哪一步失败。服务保持原有免费反查兜底，首次上线不能计为功能验收通过。

修订方案：用上述 Windows 原生 IP Helper 两步转换，避免服务请求线程启动 PowerShell、CIM 访问和 4 秒子进程截止；不保留别名索引缓存。`NET_LUID` 是 64 位值，`NET_IFINDEX` 是 32 位值，均检查 API 返回值及非零索引。公开地标在本机已验证两步 API 返回当前编号 18。原有固定高德主机、TLS 与出站接口绑定不变。更新模拟测试并先在候选进程实测，再限定覆盖已发布目标源文件；生产配置继续使用 `AMAP_INTERFACE_ALIAS=WLAN`。若 HTTP 验证仍失败，恢复首次备份的原代码和配置，并记录未修复。

Windows API 依据（2026-12-03 检索）：[ConvertInterfaceAliasToLuid](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-convertinterfacealiastoluid)、[ConvertInterfaceLuidToIndex](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-convertinterfaceluidtoindex)、[NET_LUID 定义](https://learn.microsoft.com/en-us/windows/win32/api/ifdef/ns-ifdef-net_luid_lh)。论文留痕只保存合成坐标的状态、脱敏错误码、版本/SHA、测试命令与结果。
