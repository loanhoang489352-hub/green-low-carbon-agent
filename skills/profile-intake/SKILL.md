---
name: profile-intake
description: Collect a voluntary, progressive initial low-carbon profile through the eight-step v2 questionnaire and store validated explicit answers by domain.
allowed-tools: household_profile
metadata:
  runtime-name: "profile_intake"
  version: "1.0.0"
  category: "profile"
  allow-implicit-invocation: "true"
---

## When to use

触发短语：初始化画像 / 填写问卷 / 画像采集 / onboarding / 家庭基础信息采集。仅在用户主动填写或更新引导问卷时触发，不拦截普通问答、出行或节能规划；跳过项不得推断补值。

Use the executable `ProfileIntakeSkill`, mounted by `plugins/profile_skills.py` and called by `POST /api/onboarding/submit`. Obtain the maintained schema from `GET /api/onboarding/questions?version=2`. The legacy eight-step questionnaire remains available without the version parameter.

For target-specific stage and psychological constructs, read [behavior evidence boundaries](references/behavior-evidence.md). Preserve the existing form execution contract; do not invent additional fields or infer skipped answers.

Prioritize information that changes a recommendation: city or district, focus areas, action priority, household size, commute mode, existing appliances, behavior stage and answer length. Every field is voluntary. Allow skip now and later completion; do not ask for precise home addresses. Do not require age, gender or income to begin using the agent.

Validate allowed fields, enum choices, list sizes and household numbers before writing anything. Preserve existing facts for skipped fields. Save supplied answers as `user_form` evidence with `confirmed` status. Form arrays describe the current state and replace previous selections. The main SQLite profile remains authoritative; its graph is a query projection. Report completion only after the transaction succeeds.
