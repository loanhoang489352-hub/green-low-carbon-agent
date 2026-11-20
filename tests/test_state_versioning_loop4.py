"""Real isolated SQLite CAS and enhanced-turn conflicts; no production/provider I/O."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier
import time
from types import SimpleNamespace

import pytest

from agent.routing.demand import DialogueStateStore, Demand, advance_state
from agent.routing.state_version import StateConflict, StateSnapshot, CONFLICT_MESSAGE
from agent.routing.task_context import TaskScopeError
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat


def old_database(path):
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE dialogue_state (user_id TEXT, conversation_id TEXT, state TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id,conversation_id))')
        conn.execute('INSERT INTO dialogue_state VALUES(?,?,?,?)',
                     ('synthetic-a', 'chat-a', '{"goal":"原任务"}', '2020-01-02 03:04:05'))


def test_legacy_migration_is_idempotent_and_preserves_original_payload_and_time(tmp_path):
    path = tmp_path / 'state.db'
    old_database(path)
    for _ in range(3):
        value = DialogueStateStore(path).load_for_update('synthetic-a', 'chat-a')
        assert value == {'goal': '原任务'} and value.revision == 0
    with sqlite3.connect(path) as conn:
        row = conn.execute('SELECT state,updated_at,revision FROM dialogue_state').fetchone()
        columns = [row[1] for row in conn.execute('PRAGMA table_info(dialogue_state)')]
    assert row == ('{"goal":"原任务"}', '2020-01-02 03:04:05', 0)
    assert columns.count('revision') == 1


def test_concurrent_first_migration_does_not_double_add_column(tmp_path):
    path = tmp_path / 'state.db'
    old_database(path)
    barrier = Barrier(5)

    def read():
        barrier.wait(timeout=3)
        return DialogueStateStore(path).load_for_update('synthetic-a', 'chat-a').revision

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert list(pool.map(lambda _: read(), range(5))) == [0] * 5


def test_sequential_saves_advance_revision_without_serializing_metadata(tmp_path):
    path = tmp_path / 'state.db'
    store = DialogueStateStore(path)
    state = store.load_for_update('synthetic-a', 'chat-a')
    assert isinstance(state, dict) and state == {} and state.revision == 0
    state['expected_slot'] = 'family_size'
    store.save('synthetic-a', 'chat-a', state)
    state['expected_slot'] = 'appliances'
    store.save('synthetic-a', 'chat-a', state)
    assert state.revision == 2
    assert type(store.load('synthetic-a', 'chat-a')) is dict
    with sqlite3.connect(path) as conn:
        raw, revision = conn.execute('SELECT state,revision FROM dialogue_state').fetchone()
    assert json.loads(raw) == {'expected_slot': 'appliances'} and revision == 2
    assert '_store_scope' not in raw and str(path) not in raw


def test_two_missing_snapshots_cannot_both_create_the_same_task(tmp_path):
    store = DialogueStateStore(tmp_path / 'state.db')
    first = store.load_for_update('synthetic-a', 'chat-a')
    second = store.load_for_update('synthetic-a', 'chat-a')
    first['winner'] = 1
    second['winner'] = 2
    store.save('synthetic-a', 'chat-a', first)
    with pytest.raises(StateConflict):
        store.save('synthetic-a', 'chat-a', second)
    assert second.revision == 0
    assert store.load('synthetic-a', 'chat-a')['winner'] == 1


def test_copy_and_state_advance_keep_independent_versions(tmp_path):
    store = DialogueStateStore(tmp_path / 'state.db')
    original = store.load_for_update('synthetic-a', 'chat-a')
    original = advance_state(original, Demand(domain='energy', act='plan', message='家庭节能'), '家庭节能')
    assert isinstance(original, StateSnapshot)
    store.save('synthetic-a', 'chat-a', original)
    copied = deepcopy(original)
    copied['expected_slot'] = 'appliances'
    store.save('synthetic-a', 'chat-a', copied)
    assert copied.revision == 2 and original.revision == 1
    with pytest.raises(StateConflict):
        store.save('synthetic-a', 'chat-a', original)


def test_legacy_writer_invalidates_guarded_snapshot(tmp_path):
    path = tmp_path / 'state.db'
    store = DialogueStateStore(path)
    store.save('synthetic-a', 'chat-a', {'goal': 'before'})
    stale = store.load_for_update('synthetic-a', 'chat-a')
    DialogueStateStore(path).save('synthetic-a', 'chat-a', {'goal': 'legacy-update'})
    with pytest.raises(StateConflict):
        store.save('synthetic-a', 'chat-a', stale)
    assert store.load('synthetic-a', 'chat-a') == {'goal': 'legacy-update'}


@pytest.mark.parametrize(('owner', 'conversation', 'other_db'), [
    ('synthetic-b', 'chat-a', False), ('synthetic-a', 'chat-b', False), ('synthetic-a', 'chat-a', True)])
def test_empty_snapshot_still_cannot_cross_scope(tmp_path, owner, conversation, other_db):
    store = DialogueStateStore(tmp_path / 'one.db')
    snapshot = store.load_for_update('synthetic-a', 'chat-a')
    target = DialogueStateStore(tmp_path / 'other.db') if other_db else store
    with pytest.raises(TaskScopeError):
        target.save(owner, conversation, snapshot)
    if other_db:
        assert not target.path.exists()


def test_independent_connections_race_has_one_winner(tmp_path):
    path = tmp_path / 'state.db'
    DialogueStateStore(path).save('synthetic-a', 'chat-a', {'winner': 'initial'})
    barrier = Barrier(5)

    def write(index):
        store = DialogueStateStore(path)
        value = store.load_for_update('synthetic-a', 'chat-a')
        value['winner'] = index
        barrier.wait(timeout=3)
        try:
            store.save('synthetic-a', 'chat-a', value)
            return 'saved'
        except StateConflict:
            return 'conflict'

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(write, range(5)))
    assert outcomes.count('saved') == 1 and outcomes.count('conflict') == 4
    assert DialogueStateStore(path).load_for_update('synthetic-a', 'chat-a').revision == 2


def test_other_process_update_cannot_be_overwritten_by_parent_snapshot(tmp_path):
    path = tmp_path / 'state.db'
    store = DialogueStateStore(path)
    store.save('synthetic-a', 'chat-a', {'winner': 'initial'})
    stale = store.load_for_update('synthetic-a', 'chat-a')
    source = ('from agent.routing.demand import DialogueStateStore;import sys;'
              's=DialogueStateStore(sys.argv[1]);v=s.load_for_update("synthetic-a","chat-a");'
              'v["winner"]="child";s.save("synthetic-a","chat-a",v)')
    environment = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src')}
    child = subprocess.run([sys.executable, '-c', source, str(path)], env=environment,
                           capture_output=True, text=True, timeout=10)
    assert child.returncode == 0, child.stderr
    with pytest.raises(StateConflict):
        store.save('synthetic-a', 'chat-a', stale)
    assert store.load('synthetic-a', 'chat-a')['winner'] == 'child'


def test_enhanced_turn_rejects_late_travel_output_without_saving_old_history(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    captured = []

    class Generator:
        def generate_with_llm(self, message, context):
            other = DialogueStateStore(agent._dialogue_store.path)
            value = other.load_for_update('synthetic-a', context.conversation_id)
            value['external_winner'] = 'new-current-task'
            other.save('synthetic-a', context.conversation_id, value)
            captured.append(context.conversation_id)
            return '## 第1天\n- 地点：西湖博物馆 → 断桥'

    agent.response_generator = Generator()
    with pytest.raises(StateConflict):
        agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    assert provider.requests
    latest = agent._dialogue_store.load('synthetic-a', captured[0])
    assert latest['external_winner'] == 'new-current-task'
    assert not latest['task_envelopes']['travel']['itinerary'].get('journey')
    assert not agent.short_term_memory.get_conversation_history(captured[0])


def test_async_job_conflict_has_stable_public_error_and_409_audit():
    from server.chat_jobs import ChatJobStore
    store = ChatJobStore(max_running=1)
    audits = []
    try:
        def run(*args):
            raise StateConflict()
        key = store.start('synthetic-a', run, audit=lambda *args: audits.append(args))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            result = store.poll('synthetic-a', key)
            if result['status'] != 'running' and audits:
                break
            time.sleep(.01)
        assert result['status'] == 'failed' and result['result'] is None
        assert result['error'] == {'code': 'CONFLICT', 'message': CONFLICT_MESSAGE}
        assert audits and 409 in audits[0]
    finally:
        store.shutdown(wait=True)


@pytest.fixture
def conflict_transport(monkeypatch):
    import io
    import llm.user_keys
    import utils.geolocate
    import server.chat_jobs
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    store = server.chat_jobs.ChatJobStore(max_running=1)
    monkeypatch.setattr(server.chat_jobs, 'get_chat_job_store', lambda: store)
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda _: True)
    monkeypatch.setattr(utils.geolocate, 'best_location', lambda **kw: SimpleNamespace(to_dict=lambda: {}))

    def fail(*args, **kwargs):
        raise StateConflict()

    # Inline fallback lets the legacy SSE route reach the same controlled conflict.
    handler = SimpleNamespace(current_user={'user_id': 'synthetic-a'},
        agent=SimpleNamespace(chat_enhanced=fail), _stream_agent=None,
        wfile=io.BytesIO(), headers={}, send_response=lambda *a: None,
        send_header=lambda *a: None, end_headers=lambda: None,
        send_json=lambda *a, **kw: pytest.fail('conflicted route emitted successful JSON'))
    registry = RouterRegistry()
    register_chat_routes(registry)
    yield registry, handler
    store.shutdown(wait=True)


def test_sync_conflict_maps_to_existing_409_contract(conflict_transport):
    from server.errors import APIError
    registry, handler = conflict_transport
    with pytest.raises(APIError) as error:
        registry.find('POST', '/api/chat/enhanced').handler(handler, {'message': '合成规划'})
    assert error.value.status == 409 and error.value.code == 'CONFLICT'
    assert str(error.value) == CONFLICT_MESSAGE


def test_trace_stream_conflict_is_error_event_and_never_done(conflict_transport):
    registry, handler = conflict_transport
    registry.find('POST', '/api/chat/stream-trace').handler(handler, {'message': '合成规划'})
    output = handler.wfile.getvalue().decode('utf-8')
    assert 'event: error' in output and '"code": "CONFLICT"' in output
    assert CONFLICT_MESSAGE in output and 'event: done' not in output


def test_legacy_stream_conflict_is_not_reported_as_success(conflict_transport, monkeypatch):
    from server.errors import APIError
    from llm.client import _current_user_ctx
    from server.chat_jobs import get_chat_job_store
    registry, handler = conflict_transport
    headers=[]
    handler.send_response=lambda *a:headers.append(('status',a))
    handler.send_header=lambda *a:headers.append(('header',a))
    handler.end_headers=lambda:headers.append(('end',))
    def forbidden(*a,**kw):pytest.fail('unvalidated legacy execution entered')
    handler.agent.chat_enhanced=forbidden
    monkeypatch.setitem(sys.modules, 'src.main', SimpleNamespace(get_agent=forbidden))
    with pytest.raises(APIError) as error:
        registry.find('POST', '/api/chat/stream').handler(handler, {'message': '合成规划'})
    assert error.value.status==503 and error.value.extra['reason_code']=='EXECUTION_PROTOCOL_NOT_READY'
    assert headers==[] and handler.wfile.getvalue()==b'' and _current_user_ctx.get() is None
    with get_chat_job_store().inline_turn('synthetic-a'):pass
