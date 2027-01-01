"""Synthetic conversation continuity checks, with no real model or location requests."""
import json
import sqlite3
import threading
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from server import stream_runs, conversation_archive
from server.errors import APIError
from server.routers.runs import register_run_routes
from server.routers.system import register_system_routes


@pytest.fixture()
def app(tmp_path, monkeypatch):
    store = stream_runs.StreamRunStore(db_path=tmp_path / 'runs.db')
    monkeypatch.setattr(stream_runs, '_store', store)
    monkeypatch.setattr('llm.user_keys.has_key', lambda uid: True)
    monkeypatch.setattr('utils.geolocate.best_location', lambda **kw: SimpleNamespace(to_dict=lambda: {'source': 'synthetic'}))
    db = tmp_path / 'stm.db'
    monkeypatch.setattr(conversation_archive, 'archive_path', lambda: db)
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE conversation_meta (conversation_id TEXT PRIMARY KEY, user_id TEXT)')
        conn.execute('INSERT INTO conversation_meta VALUES ("blocked-cid", "other")')
    routes = {}
    registry = SimpleNamespace(add_route=lambda method, url, fn, **kw: routes.update({(method, url): fn}))
    started = []
    monkeypatch.setattr(stream_runs, 'spawn_run', lambda sid, uid, req, *a, **kw: started.append(req))
    register_run_routes(registry)
    register_system_routes(registry)
    out = []
    handler = SimpleNamespace(current_user={'user_id': 'synthetic-user'}, headers={},
                              send_json=lambda data, status=200: out.append(data))
    yield SimpleNamespace(routes=routes, h=handler, out=out, store=store, started=started,
                          start=lambda data: routes['POST', '/api/runs'](handler, data),
                          resume=lambda: routes['POST', '^/api/runs/'](handler, {}))
    store.close()


def test_first_turn_interrupt_continue_in_same_conversation(app, monkeypatch):
    uid = 'synthetic-user'
    app.start({'message': '最初的问题', 'start_new': True, 'command_id': 'a' * 32,
               'location': {'lat': 12.3456, 'lng': 34.5678}})
    original = app.out[-1]['stream_id']
    assert '12.3456' not in json.dumps(app.store.get_run(original)['request'])
    monkeypatch.setattr('agent.run_context.current_run',
                        lambda: SimpleNamespace(user_id=uid, conversation_id='owned'))
    observed = {}

    def interrupted(user, message, cid, on_delta, **kw):
        observed.update(kw)
        on_delta('片段')
        raise RuntimeError('synthetic failure')

    stream_runs.execute_run(original, uid, app.started[0], SimpleNamespace(chat_enhanced=interrupted),
                            threading.Event(), store=app.store)
    assert observed['user_location'] == {'source': 'synthetic'}
    assert observed['command_id'] == 'a' * 32 and len(observed['command_fingerprint']) == 64
    assert app.store.get_run(original)['conversation_id'] == 'owned'
    app.h.path = f'/api/runs/{original}/continue'
    app.resume()
    app.resume()
    child = app.out[-1]['stream_id']
    assert child == app.out[-2]['stream_id'] and app.out[-1]['reused']
    assert len(app.started) == 2
    req = app.started[-1]
    assert req['start_new'] is False and req['conversation_id'] == 'owned'
    assert 'command_id' not in req and '片段' not in req['message']
    seen = []

    def resume(user, msg, cid, **kw):
        seen.extend(stream_runs.continuation_history(user, cid))
        assert not stream_runs.continuation_history('other', cid)
        assert not stream_runs.continuation_history(user, 'other')
        return SimpleNamespace(message='完成', conversation_id=cid)

    stream_runs.execute_run(child, uid, req, SimpleNamespace(chat_enhanced=resume),
                            threading.Event(), store=app.store)
    assert seen == [{'role': 'user', 'content': '最初的问题'}, {'role': 'assistant', 'content': '片段'}]
    assert not stream_runs.continuation_history(uid, 'owned')
    assert app.store.get_run(child)['status'] == 'done'


@pytest.mark.parametrize('fields', [
    {'conversation_id': 'blocked-cid'},
    {'conversation_id': 'a', 'start_new': True},
    {'plan_action': {'type': 'task_resume', 'domain': 'energy'}},
    {'conversation_id': 'a', 'plan_action': {'type': 'task_resume', 'domain': 'travel', 'extra': 1}},
    {'conversation_id': 'a', 'plan_action': {'type': 'travel_place'}},
    {'command_id': 'bad'},
])
def test_runs_reject_before_admission(app, fields):
    with pytest.raises(APIError):
        app.start({'message': '继续', **fields})
    assert not app.started


def test_cannot_replay_action_or_foreign_run(app):
    app.start({'message': '确认', 'conversation_id': 'owned', 'plan_action': {'type': 'energy_confirm'}})
    sid = app.out[-1]['stream_id']
    app.store.update_run(sid, partial_text='半截', status='failed')
    app.h.path = f'/api/runs/{sid}/continue'
    with pytest.raises(APIError):
        app.resume()
    app.h.current_user = {'user_id': 'other'}
    with pytest.raises(APIError):
        app.resume()
    app.h.current_user = {}
    with pytest.raises(APIError):
        app.start({'message': '继续', 'user_id': 'temp_01'})
    assert len(app.started) == 1


def test_public_snapshot_has_no_editable_memory_or_private_location():
    raw = {
        'task_stack': {'active': {'domain': 'travel', 'goal_summary': 'secret'}},
        'memory_recall': {'tier0_active': True, 'items': [{'content': 'secret'}], 'recalled_count': 1},
        'knowledge_telemetry': {'rag_hits': 3, 'graph_backend': 'secret'},
        'html_report_url': 'https://external.example/secret',
        'utility_mixer': {'location': 'secret'},
    }
    projected = conversation_archive._public_personalization(raw)
    assert projected['task_stack']['active']['domain'] == 'travel'
    assert projected['knowledge_telemetry']['rag_hits'] == 3
    assert projected['memory_recall']['recalled_count'] == 1
    assert 'secret' not in json.dumps(projected)
    assert conversation_archive._public_personalization(projected) == projected


def test_registered_memory_script_actually_served(app):
    h = app.h
    h.project_root = Path(__file__).resolve().parents[1]
    h.path = '/memory-continuity.js?v=20261219.2'
    h.send_response = lambda status: None
    h.send_header = lambda *args: None
    h.end_headers = lambda: None
    h.wfile = BytesIO()
    app.routes['GET', '/memory-continuity.js'](h)
    assert h.wfile.getvalue() == (h.project_root / 'web/memory-continuity.js').read_bytes()
