# 个人碳账户幂等与防双算规范（personal-carbon-account）

## 1. 实测与自报物理隔离

- `verified_co2e_kg` 仅统计 `metered`、`bill_verified`、`external_verified` 类凭证。
- `self_reported_co2e_kg` 单独统计 `self_reported`、`checkin`、`estimated` 类记录，严禁加总至实测核验余额。

## 2. 不可变因子版本与关联回算

- 历史账单永久绑定入账时的 `factor_version`（如 `2023_v1_orig:0.5306`），显式按新版因子回算仅新增 `supersedes` 关联记录，绝不覆写原单。
