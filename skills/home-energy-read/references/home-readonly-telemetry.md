# 家庭侧只读电表与 HA 安全边界规范（home-energy-read）

## 1. 电表计量不变量

- 累计读数 `100 -> 103 -> 106` 增量为 `6 kWh`（分段 `3+3`）；重复导入不增长；突降标 `meter_swap_or_reset` 待核对；缺口标未知不填零。

## 2. 只读硬红线

- 任何控制动作抛出 `ReadOnlyViolationError`（`control_calls = 0`）；撤权瞬间清空缓存并丢弃在途响应。
