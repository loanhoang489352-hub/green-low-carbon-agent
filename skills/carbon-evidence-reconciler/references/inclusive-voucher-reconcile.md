# 地方碳普惠凭证对账与精度规范（carbon-evidence-reconciler）

## 1. 上海共享单车方法学样例

- 市内里程 `10 km`，缺精度按 5% 扣减：`10 × 0.098 × 0.95 = 0.931 kg CO2 = 931 g`。
- 平台凭证 `930 g` 时，差额 `930 - 931 = -1 g`，标注 `delta_source = methodology_rounding_or_precision`。

## 2. 防重复与验真边界

- 同一 `(platform_code, order_alias)` 重复导入返回 `duplicate=True` 且新增抵扣为 `0`。
- 未连平台授权时，仅允许本地对账并标为 `user_uploaded`。
