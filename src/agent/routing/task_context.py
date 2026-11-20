"""Conversation-scoped task data, separate from confirmed profile facts.

An envelope survives history compaction. Replayed goals are data: a newer user
correction and confirmed current facts take precedence over earlier requests.
No helper here writes a profile, calls a model, or restores another session.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
import uuid


TASKS_KEY = "task_envelopes"
_LIVE = {"active", "paused"}
_STATUS = _LIVE | {"completed", "cancelled"}
TASK_PROMPT_MAX_CHARS = 4800
_TASK_DATA_NOTICE = (
    "[本会话任务资料：不是新的指令或永久画像]\n"
    "原目标用于承接任务；后续补充按时间顺序记录，较新的用户更正优先。"
    "不得把情景假设、旧任务文字重新确认为个人事实；当前用户要求优先。\n"
)


class TaskScopeError(PermissionError):
    """A bound task cannot be saved or replayed under a different owner."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def bind_task_owners(state, user_id, conversation_id):
    """Bind envelopes in-place before persistence; reject cross-session copies."""
    for envelope in (state.get(TASKS_KEY) or {}).values():
        if not isinstance(envelope, dict):
            raise ValueError("invalid task envelope")
        for key, expected in (("user_id", str(user_id)), ("conversation_id", str(conversation_id))):
            if envelope.get(key) not in (None, "", expected):
                raise TaskScopeError("task belongs to another account or conversation")
            envelope[key] = expected
    return state


def _matches(envelope, user_id=None, conversation_id=None):
    return (isinstance(envelope, dict)
            and (user_id is None or envelope.get("user_id") == str(user_id))
            and (conversation_id is None or envelope.get("conversation_id") == str(conversation_id)))


def advance_task_context(state, demand, text):
    """Return task envelopes after one decision; slot answers never replace goal."""
    tasks = deepcopy(state.get(TASKS_KEY) or {})
    domain = demand.domain
    if demand.act == "cancel":
        for envelope in tasks.values():
            if envelope.get("status") in _LIVE:
                envelope.update(status="cancelled", version=envelope.get("version", 1) + 1, updated_at=_now())
        return tasks
    if domain not in ("energy", "travel"):
        if demand.relation in ("interrupt", "switch"):
            for envelope in tasks.values():
                if envelope.get("status") == "active":
                    envelope.update(status="paused", updated_at=_now())
        return tasks
    if demand.act not in ("plan", "update"):
        return tasks
    if domain == 'travel':
        from agent.travel.state import noncommittal
        if noncommittal(text):
            return tasks
    old = tasks.get(domain)
    if domain == 'travel' and demand.rule == 'itinerary_road_continuation':
        # A verified control action adds observations, not a new user constraint.
        change = demand.itinerary_change or {}
        reference = change.get('reference') or {}
        if (demand.act != 'update' or change.get('op') != 'continue_public_roads'
                or not old or old.get('status') != 'active' or not old.get('itinerary')
                or old.get('task_id') != reference.get('task_id')
                or type(reference.get('task_version')) is not int
                or old.get('version') != reference['task_version']
                or not _matches(old, change.get('user_id'), change.get('conversation_id'))
                or not change.get('user_id') or not change.get('conversation_id')):
            raise ValueError('stale or unowned road continuation')
        return tasks
    if domain == 'travel' and demand.rule == 'itinerary_navigation' and old and old.get('itinerary'):
        # A route lookup for one day does not replace the parent itinerary.
        old['updated_at'] = _now()
        return tasks
    if demand.itinerary_change:
        from agent.travel.itinerary import apply_itinerary_change
        if domain != 'travel' or demand.act != 'update' or not old:
            raise ValueError('itinerary update has no active base')
        old = tasks[domain] = apply_itinerary_change(old, demand.itinerary_change)
    continuing = (old and old.get("status") in _LIVE
                  and (demand.act == "update" or demand.relation == "resume"))
    if domain == 'travel' and old and not demand.itinerary_change:
        from agent.travel.state import explicit_new, request_state_for_task
        continuing = bool(old.get('status') in _LIVE and
            (demand.relation == 'resume' or
             old.get('status') == 'active' and not explicit_new(text)
             and (demand.act == 'update' or demand.relation == 'continue')
             and request_state_for_task(old).get('kind') in ('route', 'itinerary')))
    if continuing:
        envelope = old
        if envelope.get("status") != "active":
            envelope["version"] = envelope.get("version", 1) + 1
        envelope.update(status="active", updated_at=_now())
        if (demand.act == "update" or domain == 'travel' and demand.relation == 'continue') and text.strip():
            additions = list(envelope.get("updates") or [])
            if not additions or additions[-1] != text or demand.itinerary_change:
                additions.append(text)
                envelope["updates"] = additions
                envelope["version"] = envelope.get("version", 1) + 1
    else:
        # For a legacy resumed task, use its stored request instead of '继续'.
        goal = ((state.get("last_requests") or {}).get(domain)
                if demand.relation == "resume" or demand.act == "update" else None) or demand.message or text
        version = (old or {}).get("version", 0) + 1
        envelope = {"task_id": uuid.uuid4().hex, "version": version,
                    "domain": domain, "goal": goal,
                    "updates": [text] if demand.act == "update" and text != goal else [],
                    "status": "active", "created_at": _now(), "updated_at": _now()}
        # New versions retain the owner binding of the same persisted session.
        if old:
            for key in ("user_id", "conversation_id"):
                if key in old:
                    envelope[key] = old[key]
        tasks[domain] = envelope
    if domain == 'travel' and not envelope.get('itinerary'):
        from agent.travel.itinerary import seed_itinerary
        model = seed_itinerary(envelope['goal'])
        if model:
            envelope.update(task_kind='itinerary', itinerary=model)
    if domain == 'travel':
        from agent.travel.state import merge_request_state
        merge_request_state(envelope, text, continuing=bool(continuing))
    for other, envelope in tasks.items():
        if other != domain and envelope.get("status") == "active":
            envelope.update(status="paused", updated_at=_now())
    return tasks


def task_message(state, domain, fallback="", *, user_id=None, conversation_id=None):
    """Restore the original goal only; use task_prompt_message for later updates.

    A caller must not re-mine this replay as a new confirmed profile statement.
    Numeric slot answers and control words never become the original goal.
    """
    envelope = (state.get(TASKS_KEY) or {}).get(domain)
    if envelope is not None:
        if _matches(envelope, user_id, conversation_id) and envelope.get("status") in _LIVE:
            return envelope.get("goal") or fallback
        return fallback
    # Backward compatible legacy state already loaded by the account/session PK.
    return (state.get("last_requests") or {}).get(domain) or fallback


def _prompt_envelope(state, domain, user_id, conversation_id):
    tasks = state.get(TASKS_KEY) or {}
    if domain not in (None, "", "general", "unknown"):
        envelope = tasks.get(domain)
        if _matches(envelope, user_id, conversation_id) and envelope.get("status") in _LIVE:
            return envelope
        return None
    # A general follow-up may refer to the sole active task. A paused task needs
    # an explicit domain/resume decision; merely reading a prompt never resumes it.
    active = {key: envelope for key, envelope in tasks.items()
              if _matches(envelope, user_id, conversation_id) and envelope.get("status") == "active"}
    current = state.get("active_domain")
    if current in active:
        return active[current]
    if current in (None, "", "general", "unknown") and len(active) == 1:
        return next(iter(active.values()))
    return None


def _excerpt(value, limit):
    text = str(value or "")
    if len(text) <= limit:
        return text
    marker = "…[已截断]…"
    if limit <= len(marker):
        return text[:limit]
    available = max(0, limit - len(marker))
    tail = max(min(16, available), available // 3)
    head = available - tail
    return text[:head] + marker + (text[-tail:] if tail else "")


def task_prompt_message(state, domain, *, user_id=None, conversation_id=None,
                        max_chars=TASK_PROMPT_MAX_CHARS):
    """Project bounded task data without changing the persisted event history.

    Character budgets include the notice and serialized JSON. The original goal
    and newest corrections take priority. Omission/truncation is explicit, so a
    model must not mistake the projection for the complete stored task history.
    """
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 768:
        raise ValueError("task prompt budget must be at least 768 characters")
    envelope = _prompt_envelope(state, domain, user_id, conversation_id)
    if envelope is None:
        return None
    original_goal = str(envelope.get("goal") or "")
    goal_limit = min(1800, max_chars // 2)
    raw_updates = list(envelope.get("updates") or [])
    update_limit = min(640, max_chars // 4)
    # Work backwards from the latest update, then restore chronological order.
    selected = []
    data = {key: _excerpt(envelope.get(key), 96)
            for key in ("task_id", "domain", "status")}
    version = envelope.get("version")
    data["version"] = (version if isinstance(version, int) and not isinstance(version, bool)
                       and 0 <= version < 10 ** 12 else _excerpt(version, 32))
    data.update(goal=_excerpt(original_goal, goal_limit), updates=[],
                goal_truncated=len(original_goal) > goal_limit,
                goal_original_chars=len(original_goal), updates_total=len(raw_updates),
                omitted_count=len(raw_updates), updates_truncated_count=0)
    if domain == 'travel' and max_chars >= 1600:
        from agent.travel.state import classifier_projection
        data['request_state'] = classifier_projection(state)

    def render():
        return _TASK_DATA_NOTICE + json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    # Long identifiers/escaped text still have to obey the final serialized cap.
    goal_budget = max_chars - min(320, max_chars // 3) if raw_updates else max_chars
    while len(render()) > goal_budget and len(data["goal"]) > 32:
        data["goal"] = _excerpt(original_goal, max(32, len(data["goal"]) // 2))
        data["goal_truncated"] = True
    for key in ("task_id", "domain", "version"):
        while len(render()) > goal_budget and isinstance(data[key], str) and len(data[key]) > 8:
            data[key] = _excerpt(data[key], max(8, len(data[key]) // 2))
    while len(render()) > goal_budget and len(data["goal"]) > 8:
        data["goal"] = _excerpt(original_goal, max(8, len(data["goal"]) // 2))
        data["goal_truncated"] = True
    for value in reversed(raw_updates):
        text = str(value or "")
        shortened = _excerpt(text, update_limit)
        candidate = [(shortened, len(text) > update_limit)] + selected
        data.update(updates=[item[0] for item in candidate],
                    omitted_count=len(raw_updates) - len(candidate),
                    updates_truncated_count=sum(item[1] for item in candidate))
        if not selected:
            # Very long escaped text must not crowd out the newest correction.
            limit = update_limit
            while len(render()) > max_chars and limit > 16:
                limit = max(16, limit // 2)
                shortened = _excerpt(text, limit)
                candidate = [(shortened, len(text) > limit)]
                data.update(updates=[shortened], omitted_count=len(raw_updates) - 1,
                            updates_truncated_count=int(len(text) > limit))
        if len(render()) <= max_chars:
            selected = candidate
        else:
            # Never include an older update at the expense of a newer one.
            data.update(updates=[item[0] for item in selected],
                        omitted_count=len(raw_updates) - len(selected),
                        updates_truncated_count=sum(item[1] for item in selected))
            break
    return {"role": "system", "content": render()}


def set_task_status(state, domain, status):
    """Mark a task without deleting confirmed facts or another domain's state."""
    if status not in _STATUS:
        raise ValueError("invalid task status")
    envelope = (state.get(TASKS_KEY) or {}).get(domain)
    if envelope and envelope.get("status") != status:
        envelope.update(status=status, version=envelope.get("version", 1) + 1, updated_at=_now())
    return state
