---
name: profile-mining
description: Mine current user profile facts and preferences from explicit self-reports in green-agent conversations, with domain isolation and evidence-backed updates.
---

Use the executable `ProfileMiningSkill` registered by `plugins/profile_skills.py`; the chat also calls the shared persistence entrypoint before routing. `execute(SkillContext)` accepts an injected `profile_manager` in metadata for isolated tests. `candidate_only=True` observes candidates without writing.

Only explicit current personal statements may update canonical facts. Questions, examples, quotations, hypothetical scenarios, another person's facts and uncertain or conflicting values do not establish the user's profile. Topic mentions can accumulate inferred interests in SQLite; they remain distinct from confirmed preferences. Never infer income, gender, precise address or medical details from conversation style.

Store canonical JSON and the graph projection in the same SQLite transaction. Keep basic, travel, home energy, diet/consumption and preference domains separate. Each confirmed value records source, status, confidence and time. Preserve prior confirmed values when no clear correction is provided. A form correction may replace a previous chat fact.

Read `user_profile.domains.profile_memory_context` before using profile data in a prompt. Only confirmed values enter its authoritative snapshot. Obsidian `derived/` notes are optional exports when configured; never treat them as a primary profile store or feed them back into profile mining. Use `sync_profile_memory` to replace working-memory snapshots and write references rather than obsolete personal values into long-term memory.
