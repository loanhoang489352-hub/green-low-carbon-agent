# 平台要求（官方维护 · 只读）

- 严禁绕过人工确认卡点；同 `idempotency_key` 异参提交必须拒绝冲突且余额零变化。
- `verified_co2e_kg` 与 `self_reported_co2e_kg` 物理隔离，自报与打卡永不计入已核验减排。
- 家庭总表已含居家 EV 充电时严禁双算；历史账单 `factor_version` 不可变。
