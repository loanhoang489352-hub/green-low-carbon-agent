from agent.trace import Trace
from server.stream_runs import StreamRunStore


def test_trace_tree_and_scope():
    events = []
    t = Trace(on_step=events.append)
    parent = t.start('travel_planning', 'travel')
    with t.children_of(parent):
        a = t.start('tool', 'map')
        b = t.start('graph', 'graph')
        t.finish(b)
        t.finish(a, status='error')
    t.finish(parent)
    t.add('done', 'done')
    assert [e.get('parent_id') for e in events] == [None, 0, 0, 0, 0, None, None]
    assert events[3]['step_id'] == b and events[3]['finished_at']
    assert events[4]['status'] == 'error'


def test_cursor_matches_snapshot(tmp_path):
    store = StreamRunStore(tmp_path/'stream.db')
    run, _ = store.start_run('u', 'key', {'message':'test'})
    store.update_run(run, status='running')
    store.append_delta(run, 'A')
    snap = store.snapshot(run, 'u')
    store.append_delta(run, 'B')
    assert snap['partial_text'] == 'A'
    assert store.events_since(run, snap['cursor'])[0]['data']['text'] == 'B'
    assert store.snapshot(run, 'other') is None


def test_worker_wire_fields(tmp_path):
    import threading
    from types import SimpleNamespace
    from server.stream_runs import execute_run

    store = StreamRunStore(tmp_path/'worker.db')
    request = {'message': 'test'}
    run, _ = store.start_run('u', 'key', request)

    class Agent:
        def chat_enhanced(self, *args, trace, **kwargs):
            root = trace.start('travel_planning', 'plan')
            with trace.children_of(root):
                child = trace.start('tool', 'verify')
                trace.finish(child, {'summary': 'verified'})
            trace.finish(root)
            return SimpleNamespace(message='ok', trace=trace.to_dict())

    execute_run(run, 'u', request, Agent(), threading.Event(), store=store)
    events = [e['data'] for e in store.events_since(run, 0) if e['type']=='status'
              and e['data'].get('step') == 'tool']
    assert len(events) == 2
    assert all(e['version'] == 1 and e['parent_id'] == 0 and e['step_id'] == 1 for e in events)
    assert events[1]['finished_at'] and events[1]['timing_kind'] == 'span'
    assert store.snapshot(run,'u')['result']['trace'][1]['parent_id'] == 0
