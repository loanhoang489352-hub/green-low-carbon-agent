# 阶段 02 · 光储谷电调度与 LCC

- 共享光伏余电 `S = max(gen - base_load, 0)` 仅分配一次，逐段满足电表功率上限与出发截止时间。
- 同步输出 NIST LCC 与隐含碳回本期，净增碳时 `recommend_replace_as_greener = False`。
