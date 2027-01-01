"""Deterministic, bounded LIFO Task Stack for multi-turn interruption resilience.

Persists inside `dialogue_state.db` alongside `task_envelopes` and `pending_tasks`.
Never mutates confirmed user profiles, never calls an LLM, and enforces strict
account/conversation ownership boundaries.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import uuid
from typing import Any, Dict, List, Optional


TASK_STACK_KEY = "task_stack"
MAX_STACK_DEPTH = 4
_LIVE_STATUSES = {"active", "suspended"}
_DOMAIN_LABELS = {
    "energy": "家庭节能",
    "travel": "低碳出行",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clip(text: Any, limit: int = 120) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(8, limit - 1)] + "…"


def _frame_kind(domain: str, state: Dict[str, Any], envelope: Optional[Dict[str, Any]] = None) -> str:
    env = envelope or (state.get("task_envelopes") or {}).get(domain) or {}
    if domain == "travel":
        if state.get("travel_intake") and (state["travel_intake"] or {}).get("queue"):
            return "travel_intake"
        if env.get("itinerary") or env.get("task_kind") == "itinerary":
            return "itinerary"
        return "route"
    if domain == "energy":
        if state.get("energy_intake") and (state["energy_intake"] or {}).get("queue"):
            return "energy_intake"
        return "energy_plan"
    return "general"


def get_stack(state: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    raw = (state or {}).get(TASK_STACK_KEY)
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict) and item.get("domain") in ("energy", "travel")]


def bind_stack_owners(state: Dict[str, Any], user_id: str, conversation_id: str) -> Dict[str, Any]:
    """Bind all stack frames to the current owner; reject cross-account copies."""
    stack = state.get(TASK_STACK_KEY)
    if not isinstance(stack, list):
        return state
    for frame in stack:
        if not isinstance(frame, dict):
            continue
        for key, expected in (("user_id", str(user_id)), ("conversation_id", str(conversation_id))):
            if frame.get(key) not in (None, "", expected):
                raise PermissionError("task_stack frame belongs to another account or conversation")
            frame[key] = expected
    return state


def _ensure_pending_task(state: Dict[str, Any], domain: str, message: str) -> None:
    if domain not in ("energy", "travel"):
        return
    pending = [dict(t) for t in (state.get("pending_tasks") or []) if isinstance(t, dict)]
    if not any(t.get("domain") == domain for t in pending):
        pending.append({"domain": domain, "message": _clip(message or _DOMAIN_LABELS.get(domain, domain), 240)})
    state["pending_tasks"] = pending[-MAX_STACK_DEPTH:]


def _remove_pending_task(state: Dict[str, Any], domain: str) -> None:
    pending = [dict(t) for t in (state.get("pending_tasks") or []) if isinstance(t, dict)]
    state["pending_tasks"] = [t for t in pending if t.get("domain") != domain]


def _frame(state, domain):
    env = (state.get("task_envelopes") or {}).get(domain) or {}
    return {
        "frame_id": env.get("task_id") or uuid.uuid4().hex[:12], "domain": domain,
        "kind": _frame_kind(domain, state, env), "status": "active",
        "goal": _clip(env.get("goal") or (state.get("last_requests") or {}).get(domain)
                      or _DOMAIN_LABELS[domain], 240),
        "suspended_reason": "", "version": int(env.get("version") or 1),
        "updated_at": _now_iso(),
    }


def remember_focus(state, *, switching=False):
    """Snapshot shared controls before switching. Intakes stay in their own domain keys."""
    domain = state.get("active_domain")
    if domain not in _DOMAIN_LABELS:
        return
    stack = get_stack(state)
    frame = next((item for item in stack if item["domain"] == domain), None)
    if frame is None:
        frame = _frame(state, domain)
        stack.append(frame)
    frame["expected_slot"] = state.get("expected_slot")
    act = state.get("dialogue_act") or {}
    if act.get("domain") == domain:
        frame["dialogue_act"] = deepcopy(act)
        if switching:
            state.pop("dialogue_act", None)
    else:
        frame.pop("dialogue_act", None)
    frame["kind"] = _frame_kind(domain, state)
    state[TASK_STACK_KEY] = stack


def _restore_focus(state, frame):
    domain = frame["domain"]
    state["active_domain"] = domain
    state["expected_slot"] = frame.get("expected_slot")
    state.pop("dialogue_act", None)
    intake = state.get(domain + "_intake") or {}
    act = frame.pop("dialogue_act", None)
    if act and act.get("domain") == domain and act.get("slot") in (intake.get("queue") or []):
        state["dialogue_act"] = act
    if domain == "energy":
        state.pop("intake_paused", None)
    elif state.get("energy_intake"):
        state["intake_paused"] = True
    frame.update(status="active", suspended_reason="", updated_at=_now_iso())
    _remove_pending_task(state, domain)


def sync_task_stack(state, demand, text, *, prev_active=""):
    """Synchronize domain frames without using pending FIFO order for resume."""
    stack = get_stack(state)
    domain = demand.domain
    if domain in _DOMAIN_LABELS and demand.act in ("plan", "update"):
        for item in stack:
            if item["domain"] != domain:
                item.update(status="suspended", suspended_reason="domain_switch")
                _ensure_pending_task(state, item["domain"], item.get("goal"))
        prior = next((item for item in stack if item["domain"] == domain), None)
        stack = [item for item in stack if item["domain"] != domain]
        frame = _frame(state, domain)
        if prior and (prior.get("frame_id") == frame["frame_id"] or demand.relation == "resume"):
            if prior.get("status") == "suspended":
                _restore_focus(state, prior)
        stack.append(frame)
        _remove_pending_task(state, domain)
    elif demand.relation in ("interrupt", "switch") or domain == "general":
        for frame in stack:
            if frame["domain"] != prev_active or frame.get("status") != "active":
                continue
            intake = state.get(prev_active + "_intake") or {}
            frame.update(status="suspended", updated_at=_now_iso(),
                         suspended_reason="intake_side_question" if intake.get("queue") else "side_question")
            if not intake.get("queue"):
                _ensure_pending_task(state, prev_active, frame.get("goal"))
    state[TASK_STACK_KEY] = stack[-MAX_STACK_DEPTH:]
    return state


def _end_frame(state, domain, status):
    """Terminate only the selected domain and wake its predecessor without executing it."""
    from .task_context import set_task_status
    if domain not in _DOMAIN_LABELS:
        raise ValueError("unknown task domain")
    stack = get_stack(state)
    was_current = (state.get("active_domain") == domain or
                   not state.get("active_domain") and stack and stack[-1]["domain"] == domain)
    set_task_status(state, domain, status)
    state.setdefault("last_requests", {}).pop(domain, None)
    _remove_pending_task(state, domain)
    state.pop(domain + "_intake", None)
    if (state.get("dialogue_act") or {}).get("domain") == domain:
        state.pop("dialogue_act", None)
    if domain == "travel":
        state.pop("travel_retry", None)
        state.pop("travel_route_pending", None)
    else:
        for key in ("intake_paused", "household_preview", "report_context"):
            state.pop(key, None)
        if status == "cancelled":
            state.pop("energy_plan_stage", None)
    remaining = [f for f in stack if f["domain"] != domain and f.get("status") in _LIVE_STATUSES]
    state[TASK_STACK_KEY] = remaining
    if was_current:
        state.update(active_domain="", expected_slot=None)
        if remaining:
            previous = remaining[-1]
            envelope = (state.get("task_envelopes") or {}).get(previous["domain"]) or {}
            if envelope.get("status") == "paused":
                # Reactivation alone does not change task inputs or rebind stale controls.
                envelope.update(status="active", updated_at=_now_iso())
            _restore_focus(state, previous)
    return remaining[-1] if remaining else None


def complete_task_frame(state: Dict[str, Any], domain: str) -> Optional[Dict[str, Any]]:
    return _end_frame(state, domain, "completed")


def cancel_task_frame(state: Dict[str, Any], domain: str) -> Optional[Dict[str, Any]]:
    return _end_frame(state, domain, "cancelled")


def top_resumable_frame(state: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return the most recent live (active or suspended) task frame for '继续' / resume."""
    if not isinstance(state, dict):
        return None
    stack = get_stack(state)
    for frame in reversed(stack):
        if frame.get("status") in _LIVE_STATUSES:
            return frame
    # Fallback to legacy envelopes or pending_tasks
    active = state.get("active_domain")
    if active in ("energy", "travel"):
        env = (state.get("task_envelopes") or {}).get(active) or {}
        return {
            "frame_id": env.get("task_id") or active,
            "domain": active,
            "kind": _frame_kind(active, state, env),
            "status": "active",
            "goal": _clip(env.get("goal") or (state.get("last_requests") or {}).get(active) or active, 240),
        }
    envelopes = state.get("task_envelopes") or {}
    paused = [
        (env.get("updated_at") or "", dom, env)
        for dom, env in envelopes.items()
        if dom in ("energy", "travel") and isinstance(env, dict) and env.get("status") in ("active", "paused")
    ]
    if paused:
        paused.sort(reverse=True)
        _, dom, env = paused[0]
        return {
            "frame_id": env.get("task_id") or dom,
            "domain": dom,
            "kind": _frame_kind(dom, state, env),
            "status": "suspended",
            "goal": _clip(env.get("goal") or dom, 240),
        }
    pending = state.get("pending_tasks") or []
    if pending and isinstance(pending[0], dict) and pending[0].get("domain") in ("energy", "travel"):
        dom = pending[0]["domain"]
        return {
            "frame_id": dom,
            "domain": dom,
            "kind": _frame_kind(dom, state),
            "status": "suspended",
            "goal": _clip(pending[0].get("message") or dom, 240),
        }
    return None


def top_resumable_domain(state: Optional[Dict[str, Any]]) -> str:
    frame = top_resumable_frame(state)
    return str(frame.get("domain") or "") if frame else ""


def task_stack_projection(
    state: Optional[Dict[str, Any]],
    *,
    user_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a clean, UI- and ContextPack-safe projection of the current task stack."""
    if not isinstance(state, dict):
        return {"active": None, "suspended": [], "total_live": 0}
    stack = get_stack(state)
    envelopes = state.get("task_envelopes") or {}
    if not stack and isinstance(envelopes, dict):
        # Synthesize read-only projection for pre-existing conversations
        for dom, env in envelopes.items():
            if dom not in ("energy", "travel") or not isinstance(env, dict):
                continue
            if env.get("status") not in ("active", "paused"):
                continue
            stack.append({
                "frame_id": env.get("task_id") or dom,
                "domain": dom,
                "kind": _frame_kind(dom, state, env),
                "status": "active" if env.get("status") == "active" else "suspended",
                "goal": _clip(env.get("goal") or _DOMAIN_LABELS.get(dom, dom), 120),
                "suspended_reason": "" if env.get("status") == "active" else "paused",
                "updated_at": env.get("updated_at") or "",
                "user_id": env.get("user_id"),
                "conversation_id": env.get("conversation_id"),
            })

    active_item = None
    suspended_items: List[Dict[str, Any]] = []
    for frame in reversed(stack):
        if user_id and frame.get("user_id") not in (None, "", str(user_id)):
            continue
        if conversation_id and frame.get("conversation_id") not in (None, "", str(conversation_id)):
            continue
        dom = frame.get("domain")
        item = {
            "frame_id": str(frame.get("frame_id") or dom),
            "domain": dom,
            "domain_label": _DOMAIN_LABELS.get(dom, dom),
            "kind": _frame_kind(dom, state),
            "status": str(frame.get("status") or "suspended"),
            "goal_summary": _clip(frame.get("goal") or _DOMAIN_LABELS.get(dom, dom), 80),
            "suspended_reason": str(frame.get("suspended_reason") or ""),
            "updated_at": str(frame.get("updated_at") or ""),
            "resume_prompt": f"继续{_DOMAIN_LABELS.get(dom, dom)}",
        }
        if item["status"] == "active" and active_item is None:
            active_item = item
        else:
            item["status"] = "suspended"
            suspended_items.append(item)

    return {
        "active": active_item,
        "suspended": suspended_items[:MAX_STACK_DEPTH],
        "total_live": (1 if active_item else 0) + len(suspended_items[:MAX_STACK_DEPTH]),
    }


def suspended_tasks_prompt_note(
    state: Optional[Dict[str, Any]],
    *,
    user_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> str:
    """Compact read-only prompt hint listing suspended tasks so the LLM never forgets them."""
    proj = task_stack_projection(state, user_id=user_id, conversation_id=conversation_id)
    suspended = proj.get("suspended") or []
    if not suspended:
        return ""
    lines = ["[本会话暂存任务（只读提醒，未经用户明确要求不自动恢复）]"]
    for item in suspended[:3]:
        lines.append(
            f"- {item['domain_label']}({item['kind']}): {item['goal_summary']}"
            + (f"（暂存原因：{item['suspended_reason']}）" if item.get("suspended_reason") else "")
        )
    return "\n".join(lines)
