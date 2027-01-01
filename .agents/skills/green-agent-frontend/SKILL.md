---
name: green-agent-frontend
description: Design or revise the green-agent chat, travel, profile, and skill-market UI in this repository while preserving its live task and browser contracts.
---

# Green Agent frontend

Use for user-facing changes in `web/` or UI contracts served by this project's API. Start from `docs/PROJECT_MEMORY.md` and the relevant design/operations record. Write the change design before modifying behavior, then record observed browser results and publication status as required by `AGENTS.md`.

## Product decisions

- Lead with the user's task: start a trip, reduce household energy, understand the answer, or find a vetted skill. Put system provenance, permissions, logs, and long explanations in progressive disclosure without hiding material decisions.
- Treat route status, map geometry, timing, and execution steps as observed data. A nicer animation or card cannot imply a route or result that has not passed server validation. Preserve the current privacy projection for historical location.
- `web/index.html` is a legacy monolith. Add a focused, cache-versioned stylesheet or module for cohesive changes; preserve existing IDs, `data-tab`, API contracts and event delegation unless an integration test covers migration.
- The skill market shows only entries returned by the server's quality gate. On cards show purpose and primary action; keep version, source, permissions, checksum and files in details. Never present a read-only system instruction as an executable installed tool.
- The pet is optional assistance. Keep answer text, map controls, modals and composer unobstructed; honor the user's saved expanded/collapsed choice.

## Browser evidence

Inspect an actual desktop and phone rendering before choosing colors or layout. Verify 1440/1280 desktop and 390/360 mobile widths, keyboard focus, touch targets, long Chinese text, empty/error/loading states, scroll and no horizontal overflow. Reuse synthetic browser fixtures for chat, market, route map and forms; keep real user data out of screenshots. Compare visible outcomes rather than matching CSS strings. For production changes, validate the frozen candidate and the served public asset after the bounded release.
