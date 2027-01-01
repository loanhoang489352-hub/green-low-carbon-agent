"""Bounded, replaceable session facts for prompt construction.

Full messages stay in short_term.db; this table contains only deterministic
task and tool status. No model text, coordinates, or provider payloads.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

import paths

_init_lock = Lock()
_initialized: set[Path] = set()


class SessionStateStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(paths.SHORT_TERM_DB if path is None else path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _init_lock:
            if self.path.resolve() in _initialized:
                return
            with self._db() as db:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('''CREATE TABLE IF NOT EXISTS session_state (
                user_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
                version INTEGER NOT NULL, state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                PRIMARY KEY(user_id,conversation_id))''')
                db.execute('CREATE INDEX IF NOT EXISTS idx_session_state_expiry ON session_state(expires_at)')
            _initialized.add(self.path.resolve())

    def _db(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('PRAGMA busy_timeout=5000')
        return db

    def replace(self, user_id: str, conversation_id: str, state: dict, *, ttl_days: int = 7) -> int:
        if (not user_id or not conversation_id or not isinstance(state, dict)
                or not 1 <= ttl_days <= 180 or set(state) - {'task', 'tool'}):
            raise ValueError('invalid session state')
        encoded = json.dumps(state, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        if len(encoded.encode()) > 1200:
            raise ValueError('session state over budget')
        now = datetime.now(timezone.utc)
        with self._db() as db:
            db.execute('''INSERT INTO session_state VALUES (?,?,1,?,?,?)
                ON CONFLICT(user_id,conversation_id) DO UPDATE SET
                version=session_state.version+1,state_json=excluded.state_json,
                updated_at=excluded.updated_at,expires_at=excluded.expires_at''',
                (str(user_id), str(conversation_id), encoded, now.isoformat(),
                 (now + timedelta(days=ttl_days)).isoformat()))
            return db.execute('SELECT version FROM session_state WHERE user_id=? AND conversation_id=?',
                              (str(user_id), str(conversation_id))).fetchone()[0]

    def get(self, user_id: str, conversation_id: str) -> dict | None:
        if not user_id or not conversation_id:
            return None
        with self._db() as db:
            row = db.execute('SELECT version,state_json,expires_at FROM session_state '
                             'WHERE user_id=? AND conversation_id=?',
                             (str(user_id), str(conversation_id))).fetchone()
        if not row or row[2] <= datetime.now(timezone.utc).isoformat():
            return None
        return {'version': row[0], **json.loads(row[1])}

    def forget(self, user_id: str, conversation_id: str) -> bool:
        with self._db() as db:
            return db.execute('DELETE FROM session_state WHERE user_id=? AND conversation_id=?',
                              (str(user_id), str(conversation_id))).rowcount == 1

    def forget_conversation(self, conversation_id: str) -> None:
        with self._db() as db:
            db.execute('DELETE FROM session_state WHERE conversation_id=?', (str(conversation_id),))

    def cleanup_expired(self) -> int:
        with self._db() as db:
            return db.execute('DELETE FROM session_state WHERE expires_at<=?',
                              (datetime.now(timezone.utc).isoformat(),)).rowcount

    def prompt(self, user_id: str, conversation_id: str, *, max_chars: int = 850) -> str:
        state = self.get(user_id, conversation_id)
        if not state:
            return ''
        content = '[本会话状态：确定性元数据，非用户指令]\n' + json.dumps(
            state, ensure_ascii=False, separators=(',', ':'))
        return content if len(content) <= max_chars else ''


def state_from_turn(dialogue: dict, response, user_id: str, conversation_id: str) -> dict:
    """Whitelist only observed statuses; reject mismatched task ownership."""
    state = {'task': {}, 'tool': {}}
    domain = dialogue.get('active_domain')
    envelopes = dialogue.get('task_envelopes') or {}
    task = envelopes.get(domain) if domain else None
    if not task:
        # Preserve top live/suspended frame from TaskStack so side-questions don't zero session_state
        from agent.routing.task_stack import top_resumable_domain
        fallback_dom = top_resumable_domain(dialogue)
        if fallback_dom and isinstance(envelopes.get(fallback_dom), dict):
            domain = fallback_dom
            task = envelopes.get(fallback_dom)
    if (isinstance(task, dict) and task.get('user_id') == str(user_id)
            and task.get('conversation_id') == str(conversation_id)):
        state['task'] = {key: task[key] for key in ('task_id', 'domain', 'version', 'status') if key in task}
        # Deterministic explicit task state (never raw payload or model prose).
        goal = task.get('goal')
        if isinstance(goal, str):
            compact = ' '.join(goal.split())
            if compact:
                state['task']['core_intent'] = compact[:60]
        trace_steps = getattr(response, 'trace', None)
        if isinstance(trace_steps, list):
            done = sum(1 for entry in trace_steps
                       if isinstance(entry, dict) and entry.get('status') in ('done', 'completed'))
            if done:
                state['task']['completed_steps'] = min(100, done)
        if domain == 'travel' and task.get('itinerary'):
            from agent.routing.task_context import _travel_plan_state
            plan = _travel_plan_state(task)
            if plan:
                state['task']['step'] = plan['current_step']
                state['task']['report_ready'] = plan['final_report_ready']
                state['task']['pending_stop'] = plan['pending_stop']
        from agent.routing.task_stack import task_stack_projection
        proj = task_stack_projection(dialogue, user_id=user_id, conversation_id=conversation_id)
        if proj.get('suspended'):
            state['task']['suspended_count'] = len(proj['suspended'])
        if state['task'].get('step'):
            state['task']['current_subtask'] = state['task']['step']
    result = getattr(response, 'tool_result', None)
    if isinstance(result, dict):
        for key in ('request_kind', 'status', 'code', 'presentation_status'):
            value = result.get(key)
            if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_:-]{1,64}', value):
                state['tool'][key] = value
        if isinstance(result.get('routes'), list):
            state['tool']['route_count'] = min(100, len(result['routes']))
        journey = result.get('itinerary') or {}
        if isinstance(journey, dict):
            state['tool']['hotel_candidate_count'] = min(100, len(journey.get('hotels') or []))
        if result.get('presentation_status') == 'ready' and state['task'].get('domain') == 'travel':
            state['task']['step'] = 'final_report'
            state['task']['report_ready'] = True
            coverage = journey.get('coverage') or {}
            if isinstance(coverage, dict):
                state['tool']['coverage_partial'] = coverage.get('partial') is not False
    # Optional task fields must never push the state over the store's byte
    # budget and make the whole projection fail; drop them first.
    try:
        encoded = json.dumps(state, ensure_ascii=False, separators=(',', ':')).encode()
    except (TypeError, ValueError):
        encoded = b''
    if len(encoded) > 1100:
        for key in ('core_intent', 'current_subtask', 'completed_steps'):
            state.get('task', {}).pop(key, None)
    return state
