# 客观可行性过滤 G 与软降权透明池规范（energy-feasibility-filter）

## 1. 硬过滤 vs 软降权

| 过滤层级 | 典型触发条件 | 处理方式 |
|---|---|---|
| 硬过滤（Hard Filter） | 租房不可改墙体/无对应家电/用户显式 `excluded_actions`/`already_doing` | 移入 `filtered_out`，附带原因 |
| 软降权（Soft Penalty） | 舒适优先与温度微调冲突、初始投入略高但可分期/享国补 | 保留在 `soft_penalized`，降低舒适维度得分并向用户透明展示 |

## 2. 透明池价值

- 让用户清楚看到「为什么某条建议排在后面」以及「还有哪些备选方案」，避免黑盒推荐引发不信任。
