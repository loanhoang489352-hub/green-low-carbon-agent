---
name: home-energy-read
description: 家庭侧只读电表导入与 Home Assistant 遥测适配器：统一累计/区间/功率计量、经 egress_guard 校验固定主机、硬拒绝设备写控制、断连或 unavailable 降级不填零、撤权即丢弃在途响应。
license: MIT
allowed-tools: "energy_planning, energy_bill_compare"
metadata:
  version: "1.0.0"
  category: "energy"
  name-cn: "家庭侧只读电表与HA遥测"
  pack-id: "smart-home-energy-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 导入家庭电表 CSV/区间读数或通过已授权家庭侧只读端点读取汇总电量与覆盖率，用于账单核验与光伏谷电排程输入。

## 何时不使用（负向排除）

- 严禁发起任何设备控制/写入调用（如 `turn_on`/`turn_off`/`set_temperature`/`call_service`）；严禁连接未授权任意主机或私网 SSRF 目标。

## 输入与输出契约

- **输入**：`meter_records[]` 或已授权 `entity_ids[]`、`revoked` 状态标志。
- **输出**：分时增量与覆盖率、`status`（`ok`/`degraded`/`needs_check`/`revoked_dropped`），断连或缺失值保持 `None` 绝不填 `0`。

## 参考手册

- 详见 [家庭侧只读电表与HA安全边界规范](references/home-readonly-telemetry.md)。
