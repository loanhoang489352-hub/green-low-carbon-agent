---
name: profile-mining
description: Mine current user profile facts and preferences from explicit self-reports in green-agent conversations, with domain isolation and evidence-backed updates.
allowed-tools: household_profile
metadata:
  runtime-name: "profile_mining"
  version: "1.0.0"
  category: "profile"
  allow-implicit-invocation: "true"
---

## When to use

触发短语：对话画像提取 / 偏好更新 / 显式事实记录。仅针对用户第一人称显式陈述生效；严格排除假设句、示例、试用、第三人称转述与疑问句。

Use the executable `ProfileMiningSkill` registered by `plugins/profile_skills.py`; the chat also calls the shared persistence entrypoint before routing. `execute(SkillContext)` accepts an injected `profile_manager` in metadata for isolated tests. `candidate_only=True` observes candidates without writing.

Read [profile and behavior evidence boundaries](references/evidence-boundaries.md) before handling intentions, outcomes or corrections. They do not authorize new psychological inference.

Only explicit current personal statements may update canonical facts. Questions, examples, quotations, hypothetical scenarios, another person's facts and uncertain or conflicting values do not establish the user's profile. Topic mentions can accumulate inferred interests in SQLite; they remain distinct from confirmed preferences. Never infer income, gender, precise address or medical details from conversation style.

Store canonical JSON and the graph projection in the same SQLite transaction. Keep basic, travel, home energy, diet/consumption and preference domains separate. Each confirmed value records source, status, confidence and time. Preserve prior confirmed values when no clear correction is provided. A form correction may replace a previous chat fact.

B2 (approved 2026-11-17) uses `user_profile.theory_profile` for target-specific TTM/TPB/ELM/SHIFT evidence. Explicit self-reports may enter the ledger; inferred stages wait for confirmation. Separate generic travel from commuting and subjective control from tool-verified feasibility. Contradictions stay unresolved until the user corrects them; review actions require a matching ledger revision. The owner can inspect, correct, reject, withdraw or delete a target at `/behavior.html`. Only confirmed, relevant, nonconflicting values enter the chat prompt; excerpts never become application instructions. This does not authorize psychological scores or automatic ranking changes.

Completion wording in chat creates a pending report only. It is neither acceptance of a recommendation nor an independent Bayesian trial. B1 remains Beta(1,1) in shadow mode: the voluntary form requires a concrete behavior, observation window, independent opportunity and consent. Preserve outcome provenance and the difference between self-report and verification.

Read `user_profile.domains.profile_memory_context` before using profile data in a prompt. Only confirmed values enter its authoritative snapshot. Obsidian `derived/` notes are optional exports when configured; never treat them as a primary profile store or feed them back into profile mining. Use `sync_profile_memory` to replace working-memory snapshots and write references rather than obsolete personal values into long-term memory.
