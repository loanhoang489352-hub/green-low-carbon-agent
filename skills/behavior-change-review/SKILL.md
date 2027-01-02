---
name: behavior-change-review
description: 结合 TTM 阶段与三态坚持率（完整执行/部分执行/未回复）执行自适应行为干预、连续未回复冷却防打扰与家庭级随机对照分组复盘，退订后严格零新提醒且沉默不扣能力分。
license: MIT
allowed-tools: "profile_read, ics_action_reminder"
metadata:
  version: "1.0.0"
  category: "behavior"
  name-cn: "行为干预自适应与三态复盘"
  pack-id: "behavior-change-review-pack"
  allow-implicit-invocation: "true"
---

## When to use

- 对家庭已制定的低碳行动计划进行周期性复盘，结合三态坚持率与执行障碍给出温和排障建议、进入免打扰冷却或执行研究对照组隔离统计。

## 何时不使用（负向排除）

- 用户未授权分组、已暂停或已退订时，严禁分组或下发任何新提醒；严禁因沉默未回复降低用户能力评分。

## 输入与输出契约

- **输入**：`PlannedOpportunity[]`、`ttm_stage`、`barrier_type`、`consent_status`、`unsubscribed`。
- **输出**：三态复盘徽章（`✓ 完整执行`/`◐ 部分执行`/`○ 未回复`）、冷却免打扰状态、`new_reminders_scheduled` 与家庭级 RCT 汇总。

## 参考手册

- 详见 [行为干预免打扰冷却与 RCT 分组规范](references/behavior-rct-cooldown.md)。
