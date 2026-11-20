---
name: profile-intake
description: Collect a voluntary, progressive initial low-carbon profile through the eight-step v2 questionnaire and store validated explicit answers by domain.
---

Use the executable `ProfileIntakeSkill`, mounted by `plugins/profile_skills.py` and called by `POST /api/onboarding/submit`. Obtain the maintained schema from `GET /api/onboarding/questions?version=2`. The legacy eight-step questionnaire remains available without the version parameter.

For target-specific stage and psychological constructs, read [behavior evidence boundaries](references/behavior-evidence.md). Preserve the existing form execution contract; do not invent additional fields or infer skipped answers.

Prioritize information that changes a recommendation: city or district, focus areas, action priority, household size, commute mode, existing appliances, behavior stage and answer length. Every field is voluntary. Allow skip now and later completion; do not ask for precise home addresses. Do not require age, gender or income to begin using the agent.

Validate allowed fields, enum choices, list sizes and household numbers before writing anything. Preserve existing facts for skipped fields. Save supplied answers as `user_form` evidence with `confirmed` status. Form arrays describe the current state and replace previous selections. The main SQLite profile remains authoritative; its graph is a query projection. Report completion only after the transaction succeeds.
