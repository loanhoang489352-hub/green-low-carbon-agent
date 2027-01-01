"""Typed energy constraints scoped to the active conversation task.

This projection does not recall vector memories, replay old user text, or
write permanent profile facts. The caller advances the task first, records
the actual current user message, then persists through DialogueStateStore.
"""
from __future__ import annotations

from datetime import datetime, timezone

from user_profile.conversation_facts import extract_priority_preference


def _active_energy(state):
    if not isinstance(state, dict) or state.get("active_domain") != "energy":
        return None
    tasks = state.get("task_envelopes")
    envelope = tasks.get("energy") if isinstance(tasks, dict) else None
    if not isinstance(envelope, dict) or envelope.get("status") != "active":
        return None
    task_id, version = envelope.get("task_id"), envelope.get("version")
    if not isinstance(task_id, str) or not task_id.strip():
        return None
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return None
    return envelope


def record_priority(state: dict, message: str) -> dict:
    """Record only a valid current-user choice in the already-advanced task.

    Mutates and returns ``state``. New envelopes are bound to owner/cid by the
    existing state store before use. No raw message is copied into provenance.
    An invalid or ambiguous new message keeps the last valid task constraint.
    """
    envelope = _active_energy(state)
    if envelope is None:
        return state
    value = extract_priority_preference(message, energy_context=True)
    if value is not None:
        envelope["priority_constraint"] = {
            "schema_version": 1, "value": value, "source": "user_explicit",
            "task_id": envelope["task_id"], "task_version": envelope["version"],
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
    return state


def priority_overlay(state: dict, *, user_id: str, conversation_id: str) -> dict:
    """Project a valid constraint only for this owner, session and active task."""
    envelope = _active_energy(state)
    if (envelope is None or not user_id or not conversation_id
            or envelope.get("user_id") != str(user_id)
            or envelope.get("conversation_id") != str(conversation_id)):
        return {}
    record = envelope.get("priority_constraint")
    if record is None:
        # Compatibility for a pre-upgrade task that stored only update text.
        # This is a task constraint, never a new permanent-profile statement.
        for update in reversed(envelope.get('updates') or []):
            value = extract_priority_preference(update)
            if value is not None:
                return {'priority': value}
        return {}
    if (not isinstance(record, dict) or type(record.get("schema_version")) is not int
            or record["schema_version"] != 1 or record.get("source") != "user_explicit"
            or record.get("task_id") != envelope["task_id"]
            or record.get("value") not in ("comfort", "easy", "money")):
        return {}
    version = record.get("task_version")
    if (not isinstance(version, int) or isinstance(version, bool)
            or not 1 <= version <= envelope["version"]):
        return {}
    return {"priority": record["value"]}
