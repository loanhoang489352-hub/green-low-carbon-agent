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
        set_task_status({TASKS_KEY: tasks}, domain, "cancelled")
        return tasks
    if domain not in ("energy", "travel"):
        if demand.relation in ("interrupt", "switch"):
            for envelope in tasks.values():
                if envelope.get("status") == "active":
                    envelope.update(status="paused", updated_at=_now())
        return tasks
    if demand.act not in ("plan", "update"):
        return tasks
    if domain == 'travel' and demand.rule in ('travel_route_confirm_action', 'natural_route_confirm'):
        # A chosen route is checked against travel_route_pending, never an itinerary edit.
        return tasks
    if domain == 'travel' and demand.relation != 'resume':
        from agent.travel.state import noncommittal
        if noncommittal(text):
            # Only a scoped, server-parsed replacement may quote its name.
            # Leave hypothetical language and reported speech untouched.
            edit = demand.itinerary_change or {}
            name = edit.get('name')
            if (demand.rule != 'itinerary_pending_replacement' or edit.get('op') != 'replace_pending_stop'
                    or not name or not any(left + name + right in text
                                           and not noncommittal(text.replace(left + name + right, name, 1))
                                           for left, right in (('“', '”'), ('「', '」'), ('"', '"')))):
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
                  and (demand.act == "update" or demand.relation == "resume" or demand.rule == "energy_confirm_action"))
    if domain == 'travel' and old and not demand.itinerary_change:
        from agent.travel.state import explicit_new, request_state_for_task
        continuing = bool(old.get('status') in _LIVE and
            (demand.relation == 'resume' or
             (old.get('status') == 'active' or state.get('active_domain') == 'travel' and demand.act == 'update')
             and not explicit_new(text)
             and (demand.act == 'update' or demand.relation == 'continue')
             and request_state_for_task(old).get('kind') in ('route', 'itinerary')))
    if continuing:
        envelope = old
        if envelope.get("status") != "active":
            # Resume changes the control version, never the observation timestamp.
            # A stale or unrelated snapshot must not become current by resuming.
            journey = (envelope.get('itinerary') or {}).get('journey') or {}
            if (domain == 'travel' and demand.relation == 'resume' and not demand.itinerary_change
                    and journey.get('choice_stage') == 'stop' and envelope.get('task_id')
                    and journey.get('task_id') == envelope['task_id']
                    and type(journey.get('task_version')) is int
                    and journey['task_version'] == envelope.get('version')):
                journey['task_version'] += 1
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
        control_only = (demand.relation == 'resume' or
                        (demand.itinerary_change or {}).get('op') == 'replace_pending_stop')
        merge_request_state(envelope, '' if control_only else text, continuing=bool(continuing))
        if not continuing and old:
            from agent.travel.intake import inherit_same_city_session_slots
            envelope = tasks[domain] = inherit_same_city_session_slots(envelope, old, text)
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


def _travel_plan_state(envelope):
    """Public, bounded plan/observation state from verified task data only."""
    from agent.travel.operation import stop_operation
    from agent.travel.selection import first_pending_stop
    model = envelope.get('itinerary') or {}
    journey = model.get('journey') or {}
    if not isinstance(journey, dict) or not journey:
        return None
    pending = first_pending_stop(journey)
    op = stop_operation(journey) if pending else None
    days = journey.get('days') or []
    expected_days = model.get('duration_days') or 0
    complete_days = (isinstance(days, list) and bool(days)
                     and (not expected_days or len(days) == expected_days)
                     and all(isinstance(day, dict) and bool(day.get('requested_places')) for day in days))
    missing = [str(item)[:40] for item in (journey.get('missing_fields') or [])[:8]]
    coverage = journey.get('coverage') or {}
    verified = not coverage.get('partial', True)
    hotel_required = bool(journey.get('hotel_choice_required'))
    selected_hotel = (journey.get('selected_hotel') or {}).get('id')
    ready = not missing and complete_days and pending is None and verified and (not hotel_required or bool(selected_hotel))
    confirmed_names = (
        list(op.get('confirmed_names') or []) if op else [
            str(p.get('name'))[:40]
            for d in days if isinstance(d, dict)
            for p in (d.get('places') or [])
            if isinstance(p, dict) and p.get('selection_status') == 'user_confirmed'
            and p.get('status') == 'verified' and p.get('name')
        ][:8]
    )
    state_out = {'current_step': 'final_report' if ready else
            'collect_constraints' if missing else 'verify_places' if not complete_days else 'confirm_place' if pending else
            'verify_routes' if not verified else 'confirm_hotel',
            'pending_stop': pending, 'missing_fields': missing,
            'confirmed_names': confirmed_names,
            'verified_places': int(coverage.get('places_verified') or 0),
            'verified_legs': int(coverage.get('legs_verified') or 0),
            'route_coverage_complete': verified,
            'hotel_candidate_count': min(30, len(journey.get('hotels') or [])),
            'hotel_choice_required': hotel_required,
            'selected_hotel_id': str(selected_hotel)[:80] if selected_hotel else None,
            'final_report_ready': ready}
    if op:
        state_out['pending_operation'] = {
            'day': op.get('day'),
            'place_index': op.get('place_index'),
            'target_name': op.get('target_name') or '',
            'status': op.get('status') or 'not_loaded',
            'action': op.get('action') or 'verify_stop',
            'candidate_count': int(op.get('candidate_count') or 0),
        }
    return state_out


def minimal_task_projection(state, domain=None, *, user_id=None, conversation_id=None):
    """Unified minimal active-task projection shared across all model entry points."""
    envelope = _prompt_envelope(state or {}, domain, user_id, conversation_id)
    if envelope is None:
        return None
    updates = list(envelope.get("updates") or [])
    proj = {
        "task_id": _excerpt(envelope.get("task_id"), 96),
        "domain": _excerpt(envelope.get("domain"), 32),
        "status": _excerpt(envelope.get("status"), 32),
        "version": envelope.get("version"),
        "goal": _excerpt(envelope.get("goal") or "", 400),
        "latest_update": _excerpt(updates[-1], 240) if updates else None,
        "updates_total": len(updates),
    }
    if proj["domain"] == "travel":
        plan_state = _travel_plan_state(envelope)
        if plan_state:
            proj["plan_state"] = plan_state
    return proj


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
    if envelope.get("domain") == 'travel' and max_chars >= 960:
        from agent.travel.state import classifier_projection
        if max_chars >= 1600:
            data['request_state'] = classifier_projection(state)
        plan_state = _travel_plan_state(envelope)
        if plan_state:
            data['plan_state'] = plan_state

    def render():
        return _TASK_DATA_NOTICE + json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    if len(render()) > max_chars:
        data.pop('request_state', None)
    if len(render()) > max_chars:
        data.pop('plan_state', None)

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
