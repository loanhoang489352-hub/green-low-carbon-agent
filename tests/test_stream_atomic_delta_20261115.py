import sqlite3
import pytest
from server import stream_runs as module


@pytest.fixture
def active(tmp_path):
    store = module.StreamRunStore(db_path=tmp_path / 'stream.db')
    sid, _ = store.start_run('synthetic', 'command', {'message': 'synthetic'})
    store.update_run(sid, status=module.STATUS_RUNNING)
    return store, sid


def test_delta_event_and_snapshot_visible_when_published(active, monkeypatch):
    store, sid = active
    seen = []
    class Hub:
        def publish(self, stream_id, event):
            reader = module.StreamRunStore(db_path=store.db_path)
            seen.append((reader.get_run(stream_id)['partial_text'], reader.events_since(stream_id)))
    monkeypatch.setattr(module, 'get_hub', lambda: Hub())
    assert store.append_delta(sid, '中') == 1
    assert store.append_delta(sid, '文') == 2
    assert seen[0][0] == '中'
    assert len(seen[0][1]) == 1
    assert seen[1][0] == '中文'
    assert len(seen[1][1]) == 2


def test_snapshot_failure_rolls_back_event_and_does_not_publish(active, monkeypatch):
    store, sid = active
    conn = sqlite3.connect(store.db_path)
    conn.execute("CREATE TRIGGER fail_partial BEFORE UPDATE OF partial_text ON stream_runs BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END")
    conn.commit(); conn.close()
    class Hub:
        def publish(self, *args):
            pytest.fail('uncommitted event was published')
    monkeypatch.setattr(module, 'get_hub', lambda: Hub())
    with pytest.raises(sqlite3.IntegrityError):
        store.append_delta(sid, 'lost')
    assert store.events_since(sid) == []
    assert store.get_run(sid)['partial_text'] == ''


@pytest.mark.parametrize('status', ['done', 'cancelled', 'failed', 'interrupted'])
def test_late_delta_rejected(active, status):
    store, sid = active
    store.finish_run(sid, status)
    with pytest.raises(ValueError):
        store.append_delta(sid, 'late')
    assert store.events_since(sid) == []
    assert store.get_run(sid)['partial_text'] == ''


def test_unknown_run_cannot_create_orphan_delta(active):
    store, _ = active
    with pytest.raises(ValueError):
        store.append_delta('unknown', 'text')
    assert store.events_since('unknown') == []


def test_legacy_split_write_reproduces_recovery_gap(active, monkeypatch):
    """Execute the exact prior two-call order, retaining an honest counterexample."""
    store, sid = active
    observed = []
    class Hub:
        def publish(self, stream_id, event):
            observed.append(store.get_run(stream_id)['partial_text'])
    monkeypatch.setattr(module, 'get_hub', lambda: Hub())
    store.append_event(sid, 'delta', {'text': 'old pattern'})
    assert observed == ['']
    conn = sqlite3.connect(store.db_path)
    conn.execute("CREATE TRIGGER fail_old_partial BEFORE UPDATE OF partial_text ON stream_runs BEGIN SELECT RAISE(ABORT, 'synthetic crash'); END")
    conn.commit(); conn.close()
    with pytest.raises(sqlite3.IntegrityError):
        store.append_partial(sid, 'old pattern')
    assert len(store.events_since(sid)) == 1
    assert store.get_run(sid)['partial_text'] == ''
