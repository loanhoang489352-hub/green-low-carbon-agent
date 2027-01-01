"""Synthetic cancellation, ownership, recovery and stream consistency tests."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from server import stream_runs as streams
from tests import test_experience_chat_entry_20261028 as chat_fixtures
from tests import test_memory_session_link_20261219 as session_fixtures
from tests import test_stream_runs as run_fixtures
from tests.test_stream_runs import _FakeAgent, _FakeResponse

chat = chat_fixtures.chat
store = run_fixtures.store
app = session_fixtures.app


def test_multiple_stores_start_once(tmp_path):
    stores = [streams.StreamRunStore(tmp_path / 'runs.db') for _ in range(6)]
    barrier = threading.Barrier(len(stores))

    def start(item):
        barrier.wait(timeout=8)
        return item.start_run('owner', 'same', {'message': 'sample'})

    try:
        with ThreadPoolExecutor(len(stores)) as pool:
            attempts = list(pool.map(start, stores))
        assert len(set(sid for sid, _ in attempts)) == 1
        assert sum(created for _, created in attempts) == 1
    finally:
        for s in stores:
            s.close()


def test_no_queue_reset_or_late_rollback(store):
    sid, _ = store.start_run('owner', 'one', {})
    assert store.claim_run(sid, 'owner')
    store.update_run(sid, status='queued')
    assert not store.claim_run(sid, 'owner')
    assert not store.remove_run(sid)
    assert store.get_run(sid)['status'] == 'running'
    store.finish_run(sid, 'interrupted')
    assert not store.remove_run(sid)
    assert store.get_run(sid)['status'] == 'interrupted'


@pytest.mark.parametrize('saved,expected', [(False, 'cancelled'), (True, 'done')])
def test_no_delta_after_stop(store, saved, expected):
    sid, _ = store.start_run('owner', 'blocked', {'message': 'sample'})
    entered, exit_call = threading.Event(), threading.Event()

    def blocked(*args, **kwargs):
        entered.set()
        assert exit_call.wait(8)
        result = _FakeResponse('late')
        result.personalization_info = {'conversation_commit': {'saved': saved}}
        return result

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(
            streams.execute_run,
            sid,
            'owner',
            {},
            SimpleNamespace(chat_enhanced=blocked),
            store.cancel_event(sid),
            store,
        )
        try:
            assert entered.wait(8)
            assert store.request_cancel(sid)
            assert store.get_run(sid)['status'] == 'running'
        finally:
            exit_call.set()
        job.result(timeout=8)
    run = store.get_run(sid)
    assert run['status'] == expected
    assert not store.request_cancel(sid)
    assert bool(run.get('result')) == saved
    assert [e['type'] for e in store.events_since(sid) if e['type'] in ('error', 'result')] == [
        'result' if saved else 'error'
    ]


def test_pre_cancelled_run_never_enters_agent(store):
    sid, _ = store.start_run('owner', 'early', {})
    agent = _FakeAgent(pieces=(), steps=())
    event = store.cancel_event(sid)
    event.set()
    streams.execute_run(sid, 'owner', {}, agent, event, store)
    assert agent.calls == 0
    assert store.get_run(sid)['status'] == 'cancelled'


def test_late_status_never_published(store):
    sid, _ = store.start_run('owner', 'late', {})
    store.finish_run(sid, 'interrupted')
    store.append_event(sid, 'status', {'phase': 'late'})
    assert not store.events_since(sid)


def test_snapshot_and_terminal_event_are_committed_together(store):
    sid, _ = store.start_run('owner', 'atomic', {})
    with sqlite3.connect(store.db_path) as db:
        db.executescript("""
        CREATE TRIGGER require_terminal_event BEFORE UPDATE OF status ON stream_runs
        WHEN NEW.status IN ('done','cancelled','failed') AND NOT EXISTS
        (SELECT 1 FROM stream_events WHERE stream_id=NEW.stream_id AND type IN ('result','error'))
        BEGIN SELECT RAISE(ABORT,'incomplete snapshot'); END;
        """)
    streams.execute_run(sid, 'owner', {}, _FakeAgent(), threading.Event(), store)
    assert store.get_run(sid)['status'] == 'done'


def test_continuation_uses_suffix_and_respects_chunk_boundaries(store):
    head = '甲乙丙丁戊己庚辛'
    tail = '西湖到断桥这段可以步行'
    prefix = head + '和其他内容' + tail
    assert streams.trim_overlap(prefix, head + '这是一种新解释') == head + '这是一种新解释'
    assert streams.trim_overlap(prefix, tail + '，再去博物馆') == '，再去博物馆'
    sid, _ = store.start_run('owner', 'part', {})
    streams.execute_run(
        sid,
        'owner',
        {'continuation_prefix': prefix},
        _FakeAgent(pieces=(tail[:2], tail[2:6], tail[6:] + '，再', '去博物馆')),
        threading.Event(),
        store,
    )
    run = store.get_run(sid)
    emitted = ''.join(e['data']['text'] for e in store.events_since(sid) if e['type'] == 'delta')
    assert emitted == run['partial_text'] == run['result']['message'] == '，再去博物馆'


def test_repeat_continuation_keeps_bounded_context(app):
    app.start({'message': '原始目标', 'conversation_id': 'owned'})
    chunks = ['甲' * 4200 + '前次内容', '新内容']
    for n, text in enumerate(chunks):
        parent = app.out[-1]['stream_id']
        app.store.append_partial(parent, text)
        assert app.store.finish_run(parent, 'interrupted')
        app.h.path = f'/api/runs/{parent}/continue'
        app.resume()
        req = app.started[-1]
        assert req['original_message'] == '原始目标'
        assert req['continuation_prefix'] == ''.join(chunks[: n + 1])[-4000:]
        assert req['conversation_id'] == 'owned'
        assert not (set(req) & {'location', 'plan_action', 'command_id'})


def test_stop_after_actual_chat_save_preserves_result(store, chat, monkeypatch):
    agent, _ = chat
    request = {'message': '从上海虹桥站去杭州玩两天', 'start_new': True}
    sid, _ = store.start_run('synthetic-a', 'saved', request)
    saved = agent._save_conversation
    stop = []

    def on_save(*args, **kwargs):
        done = saved(*args, **kwargs)
        assert done
        stop.append(store.request_cancel(sid))
        return done

    monkeypatch.setattr(agent, '_save_conversation', on_save)
    streams.execute_run(sid, 'synthetic-a', request, agent, store.cancel_event(sid), store)
    run = store.get_run(sid)
    assert stop == [False] and run['status'] == 'done'
    assert run['result']['personalization']['conversation_commit']['saved']
    assert len(agent.short_term_memory.get_conversation_history(run['conversation_id'])) == 2


def test_real_chat_continuation_preserves_goal_task_and_history(store, chat, monkeypatch):
    from copy import deepcopy

    from agent.core import EnhancedAgentResponse

    agent, _ = chat
    uid = 'synthetic-a'
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    cid = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True).conversation_id
    old = deepcopy(agent._dialogue_store.load(uid, cid))
    original = '说明节能灯的工作原理'
    prefix = '第一部分讲述发光的原理。'
    rest = '第二部分比较光效。'
    agent.use_llm = True
    seen = []

    def resume(user, msg, conversation_id, **kw):
        seen.extend(agent._history_for_turn(conversation_id, msg, user))
        kw['on_delta'](prefix[:4])
        kw['on_delta'](prefix[4:] + rest)
        return EnhancedAgentResponse(message=prefix + rest, conversation_id=cid, intent='advice_request')

    monkeypatch.setattr(agent, 'chat_react', resume)
    request = {
        'message': '请从上一轮回答中断处继续，不要重复已经输出的内容。',
        'original_message': original,
        'conversation_id': cid,
        'continuation_prefix': prefix,
    }
    sid, _ = store.start_run(uid, 'continued', request)
    streams.execute_run(sid, uid, request, agent, store.cancel_event(sid), store)
    new = agent._dialogue_store.load(uid, cid)
    run = store.get_run(sid)
    assert run['status'] == 'done', run.get('error')
    assert [item['content'] for item in seen[-2:]] == [original, prefix]
    assert new['task_envelopes'] == old['task_envelopes']
    assert new.get('travel_intake') == old.get('travel_intake')
    assert run['partial_text'] == run['result']['message'] == rest
    history = agent.short_term_memory.get_conversation_history(cid)
    assert [item['content'] for item in history[-2:]] == [original, prefix + rest]


def test_finish_loser_rolls_back_event(store):
    sid, _ = store.start_run('owner', 'lose', {})
    store.finish_run(sid, 'interrupted')
    assert not store.finish_run(sid, 'done', result={'message': 'late'}, emit_terminal=True)
    assert not store.events_since(sid)


def test_scheduling_a_finished_run_does_not_initialize_agent(store):
    sid, _ = store.start_run('owner', 'complete', {})
    store.finish_run(sid, 'done')
    calls = []
    streams.spawn_run(sid, 'owner', {}, lambda: calls.append(True), store)
    assert not calls and sid not in store._cancel_events


def test_no_cross_owner_child(store):
    sid, _ = store.start_run('owner', 'part', {})
    with pytest.raises(ValueError):
        store.start_run('other', 'part', {}, parent_stream_id=sid)
    assert store.find_stream_id('other', 'part') is None


def test_replay_over_two_pages_and_last_event_id(app):
    import io
    import json
    import re

    uid = 'synthetic-user'
    sid, _ = app.store.start_run(uid, 'pages', {'message': 'test'})
    assert app.store.claim_run(sid, uid)
    size = 4501
    with sqlite3.connect(app.store.db_path) as db:
        db.executemany(
            "INSERT INTO stream_events (stream_id, seq, ts, type, data) VALUES (?, ?, 0, 'delta', ?)",
            [(sid, i, json.dumps({'text': 'x'})) for i in range(1, size + 1)],
        )
    app.store.append_partial(sid, 'x' * size)
    app.store.finish_run(sid, 'cancelled', error={'code': 'CANCELLED'}, emit_terminal=True)
    get = app.routes['GET', '^/api/runs/']
    cursor = 0
    for n in range(3):
        app.h.path = f'/api/runs/{sid}/events?after={cursor}'
        get(app.h)
        page = app.out[-1]
        assert page['has_more'] == (n < 2)
        assert [e['seq'] for e in page['events']] == list(range(cursor + 1, page['cursor'] + 1))
        cursor = page['cursor']
    assert cursor == size + 1 and page['events'][-1]['type'] == 'error'
    app.h.path = f'/api/runs/{sid}/events?after=7'
    app.h.headers = {'Accept': 'text/event-stream', 'Last-Event-ID': '10'}
    app.h.wfile = io.BytesIO()
    app.h.send_response = app.h.send_header = app.h.end_headers = lambda *a: None
    get(app.h)
    payload = app.h.wfile.getvalue().decode()
    assert [int(x) for x in re.findall(r'^id: (\d+)', payload, re.M)] == list(range(11, size + 2))
    assert payload.count('event: error') == payload.count('event: end') == 1


def test_retracted_continuation_never_falls_back_to_different_topic(chat, store, monkeypatch):
    from agent import turn_memory
    from agent.core import EnhancedAgentResponse

    agent, _ = chat
    uid = 'synthetic-a'
    cid = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True).conversation_id
    original = '合成撤回问题'
    prefix = '已撤回的合成片段'
    original_visible = turn_memory.visible_history

    def visible(user, entries):
        if any(row.get("content") == original for row in entries):
            return []
        return original_visible(user, entries)

    agent.use_llm = True
    calls = []

    def wrong(*a, **kw):
        calls.append(True)
        return EnhancedAgentResponse(message='无关的答案', conversation_id=cid, intent='advice_request')

    monkeypatch.setattr(turn_memory, "visible_history", visible)
    monkeypatch.setattr(agent, "chat_react", wrong)
    request = {
        'conversation_id': cid,
        'original_message': original,
        'continuation_prefix': prefix,
        'message': '请从上一轮回答中断处继续，不要重复已经输出的内容。',
    }
    before = agent._dialogue_store.load(uid, cid)
    sid, _ = store.start_run(uid, 'withdrawn', request)
    streams.execute_run(sid, uid, request, agent, store.cancel_event(sid), store)
    assert not calls
    result = store.get_run(sid)['result']
    assert '无法' in result['message'] and '重新' in result['message']
    assert result['personalization']['run']['status'] == 'waiting_user'
    assert agent._dialogue_store.load(uid, cid)['task_envelopes'] == before['task_envelopes']
    assert not any(
        original in row['content'] or prefix in row['content']
        for row in agent.short_term_memory.get_conversation_history(cid)
    )


def test_cooperative_stop_while_sdk_still_blocked(store):
    import time

    from agent.llm_wait import sync_llm_operation
    from agent.run_context import scoped_agent_run

    entered, release, exited = threading.Event(), threading.Event(), threading.Event()

    def sdk(timeout):
        entered.set()
        try:
            assert release.wait(12)
            return _FakeResponse('late result')
        finally:
            exited.set()

    class Agent:
        @scoped_agent_run
        def chat_enhanced(
            self, user_id, message, conversation_id=None, on_delta=None, cancel_event=None, **kwargs
        ):
            on_delta('saved fragment')
            return sync_llm_operation(sdk, 20)

    sid, _ = store.start_run('owner', 'sdk', {'conversation_id': 'owned'})
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(
            streams.execute_run,
            sid,
            'owner',
            {'message': 'example', 'conversation_id': 'owned'},
            Agent(),
            store.cancel_event(sid),
            store,
        )
        try:
            assert entered.wait(5)
            start = time.monotonic()
            assert store.request_cancel(sid)
            future.result(timeout=3)
            elapsed = time.monotonic() - start
            print('observed cooperative stop ms', round(elapsed * 1000, 2))
            assert not exited.is_set()
            before = store.snapshot(sid, 'owner')
            assert before['status'] == 'cancelled' and before['partial_text'] == 'saved fragment'
        finally:
            release.set()
        assert exited.wait(3)
    assert before == store.snapshot(sid, 'owner')
    assert [e['type'] for e in store.events_since(sid)] == ['status', 'delta', 'error']


def test_rollback_on_failed_terminal_snapshot(store):
    sid, _ = store.start_run('owner', 'terminal_failure', {})
    assert store.claim_run(sid, 'owner')
    with sqlite3.connect(store.db_path) as db:
        db.execute("""CREATE TRIGGER fail_commit BEFORE UPDATE OF status ON stream_runs
          WHEN NEW.status = 'done' BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        store.finish_run(sid, 'done', result={'message': 'late'}, emit_terminal=True)
    assert store.get_run(sid)['status'] == 'running'
    assert not store.events_since(sid)


@pytest.mark.parametrize('terminal', ['interrupted', 'failed', 'cancelled'])
def test_recovery_before_first_new_delta_keeps_earlier_tail(app, terminal):
    import json

    app.start({'message': '合成问题', 'conversation_id': 'owned'})
    parent = app.out[-1]['stream_id']
    app.store.append_partial(parent, '合成回答片段')
    app.store.finish_run(parent, 'interrupted')
    app.h.path = f'/api/runs/{parent}/continue'
    app.resume()
    child = app.out[-1]['stream_id']
    assert app.store.finish_run(child, terminal)
    for suffix in ('', '/events'):
        app.h.path = f'/api/runs/{child}{suffix}'
        app.routes['GET', '^/api/runs/'](app.h)
        snapshot = app.out[-1]
        assert snapshot['partial_text'] == ''
        assert '合成回答片段' not in json.dumps(snapshot, ensure_ascii=False)
        assert snapshot['can_continue'] is True
    app.h.path = f'/api/runs/{child}/continue'
    app.resume()
    app.resume()
    assert app.out[-1]['reused'] and app.out[-1]['stream_id'] == app.out[-2]['stream_id']
    assert app.out[-1]['stream_id'] not in (child, parent)
    assert len(app.started) == 3
    assert app.started[-1] == app.started[-2]


def test_empty_first_attempt_has_nothing_to_continue(app):
    from server.errors import APIError

    app.start({'message': '合成问题', 'conversation_id': 'owned'})
    sid = app.out[-1]['stream_id']
    assert app.store.finish_run(sid, 'failed')
    app.h.path = f'/api/runs/{sid}'
    app.routes['GET', '^/api/runs/'](app.h)
    assert not app.out[-1]['can_continue']
    app.h.path += '/continue'
    with pytest.raises(APIError):
        app.resume()
    assert len(app.started) == 1
