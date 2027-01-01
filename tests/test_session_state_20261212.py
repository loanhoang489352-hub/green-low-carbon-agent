from pathlib import Path
from types import SimpleNamespace
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from memory.session_state import SessionStateStore, state_from_turn
from memory.short_term import ShortTermMemory


def test_session_state_owner_budget_replace_expire_and_forget(tmp_path):
    path = tmp_path / 'short.db'
    store = SessionStateStore(path)
    state = {'task': {'task_id': 't1', 'version': 2, 'step': 'confirm_place'},
             'tool': {'request_kind': 'itinerary', 'route_count': 2}}
    assert store.replace('u1', 'c1', state) == 1
    assert store.replace('u1', 'c1', {'task': {}, 'tool': {}}) == 2
    assert store.get('u2', 'c1') is None
    assert 't1' not in store.prompt('u1', 'c1')
    assert store.get('u1', 'c1')['version'] == 2
    with sqlite3.connect(path) as db:
        db.execute("UPDATE session_state SET expires_at='2000-01-01T00:00:00+00:00'")
    assert store.get('u1', 'c1') is None
    assert store.cleanup_expired() == 1
    assert store.replace('u1', 'c1', state) == 1
    assert store.forget('u1', 'c1')
    assert store.get('u1', 'c1') is None


def test_session_projection_omits_raw_tool_payload_and_unowned_task():
    dialogue = {'active_domain': 'travel', 'task_envelopes': {'travel': {
        'user_id': 'other', 'conversation_id': 'c1', 'task_id': 'secret-task',
        'domain': 'travel', 'version': 1, 'status': 'active'}}}
    response = SimpleNamespace(tool_result={'request_kind': 'itinerary', 'routes': [1, 2],
        'origin': 'private location', 'provider_payload': {'secret': 'raw'}})
    projected = state_from_turn(dialogue, response, 'u1', 'c1')
    assert projected['task'] == {}
    assert projected['tool']['request_kind'] == 'itinerary'
    assert projected['tool']['route_count'] == 2
    assert 'private location' not in str(projected)
    assert 'provider_payload' not in str(projected)


def test_deleting_short_term_conversation_deletes_session_state(tmp_path):
    path = tmp_path / 'short.db'
    short = ShortTermMemory(db_path=path)
    short.add_messages('c1', [{'role': 'user', 'content': 'synthetic'}], user_id='u1')
    state = SessionStateStore(path)
    state.replace('u1', 'c1', {'task': {}, 'tool': {}})
    assert short.delete_conversation('c1')
    assert state.get('u1', 'c1') is None
