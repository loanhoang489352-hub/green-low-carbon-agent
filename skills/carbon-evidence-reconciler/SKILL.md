---
name: carbon-evidence-reconciler
description: 对账地方碳普惠平台骑行/公交凭证、方法学版本与精度扣减，区分积分、用户上传凭证与官方验真状态，重复导入零新增抵扣，未连平台绝不显示官方验真。
license: MIT
allowed-tools: "carbon_inclusive_estimator, carbon_calc"
metadata:
  version: "1.0.0"
  category: "carbon"
  name-cn: "地方碳普惠凭证与方法学对账"
  pack-id: "personal-carbon-account-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 用户导入上海/北京/广东等地方碳普惠平台骑行或低碳出行凭证，需要核对平台估算值与本地方法学测算差额及去重入账。

## 何时不使用（负向排除）

- 在未获得平台官方授权连接前，禁止将用户上传截图或积分标记为 `official_verified`。

## 输入与输出契约

- **输入**：`platform_code`、`order_alias`、`distance_km`、`voucher_g`、`method_version`、`precision`、`platform_connected`。
- **输出**：`estimated_g`、`delta_g`、`delta_source`、`voucher_status`（`points`/`user_uploaded`/`official_verified`）、`duplicate`。

## 参考手册

- 详见 [地方碳普惠凭证对账与精度规范](references/inclusive-voucher-reconcile.md)。
