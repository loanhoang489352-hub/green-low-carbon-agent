"""Bounded production-like run queue with real GreenAgent, local storage and no network."""
import collections
import json
import math
import os
from pathlib import Path
import sys
import time
import threading
import tempfile


def isolated_setup(*, loopback=None):
    root = Path(__file__).resolve().parents[1]
    output = root / '.dev-run'
    output.mkdir(exist_ok=True)
    directory = Path(tempfile.mkdtemp(dir=output, prefix='react-200-'))
    os.environ.update(DATA_DIR=str(directory), ENV_FILE=str(directory / '.no-env'), LLM_MOCK='true', UNDERSTANDING_MODE='rules',
                      JEV_ROUTING_MODE='off', USE_LANGGRAPH='false', ENV='test',
                      HF_HUB_OFFLINE='1', GAODE_API_KEY='', NEO4J_URI='')
    sys.path.insert(0, str(root / 'src'))

    def guard(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo', 'socket.bind'):
            address = args[1] if event != 'socket.getaddrinfo' else args[:2]
            if event == 'socket.bind' and loopback is not None and address == ('127.0.0.1', 0):
                return
            if not loopback or address != loopback[0]:
                raise OSError('offline benchmark')
        if event == 'sqlite3.connect' and args[0] != ':memory:':
            raw = str(args[0])
            db = Path.from_uri(raw.split('?', 1)[0]) if raw.startswith('file:') else Path(raw)
            if not db.resolve().is_relative_to(directory):
                raise RuntimeError('unexpected database outside isolated directory: ' + Path(args[0]).name)
    sys.addaudithook(guard)
    from db_schema import init_all_schemas
    from agent.core import GreenAgent
    from server import chat_jobs
    from server.stream_runs import StreamRunStore
    init_all_schemas()
    from agent.routing.demand import initialize_dialogue_wal
    assert initialize_dialogue_wal()
    agent = GreenAgent(use_llm=False, enable_rag=False)
    agent.profile_manager.create_profile('warm-up')
    warm = agent.chat_enhanced('warm-up', '我要去南京', start_new=True)
    assert warm.personalization_info['runtime']['decision'] == 'ask_user'
    store = StreamRunStore(directory / 'bench-stream.db')
    jobs = chat_jobs._store = chat_jobs.ChatJobStore(max_running=8, max_queued=192)
    users = [f'bench-{i:03d}' for i in range(200)]
    for user in users:
        agent.profile_manager.create_profile(user)

    return agent, users, store, jobs, directory


def main():
    agent, users, store, jobs, directory = isolated_setup()
    from server.stream_runs import spawn_run
    gate = threading.Event()
    starts = {}
    ids = {}

    def admit(user):
        request = {'message':'我要去南京', 'start_new':True}
        sid, created = store.start_run(user, 'request-' + user, request)
        assert created

        def active():
            if not gate.wait(90):
                raise TimeoutError('admission gate')
            starts[sid] = time.time()
            return agent
        spawn_run(sid, user, request, active, store=store)
        return sid

    def metrics(seconds):
        ms = sorted(value*1000 for value in seconds)
        return {name:round(ms[math.ceil(p*len(ms))-1]) for name, p in
                [('p50',.5), ('p95',.95), ('p99',.99), ('max',1)]} if ms else {}

    try:
        before = time.perf_counter()
        for user in users:
            ids[user] = admit(user)
        admitted = time.perf_counter() - before
        released = time.time()
        gate.set()
        pending, finished = dict(ids), {}
        while pending and time.time() < released + 300:
            time.sleep(.5)
            for user, sid in list(pending.items()):
                row = store.get_run(sid, user)
                if row['status'] in ('done','failed','cancelled','interrupted'):
                    finished[user] = row
                    pending.pop(user)
        rows = list(finished.values())
        isolated = all(store.get_run(sid, 'other-account') is None for sid in ids.values())
        results = [(r.get('result') or {}) for r in rows]
        decisions = [(r.get('personalization') or {}).get('runtime') or {} for r in results]
        passed = sum(d.get('decision') == 'ask_user' and d.get('steps', [{}])[-1].get('action') == 'travel.form'
                     for d in decisions)
        unique = len({r.get('conversation_id') for r in results if r.get('conversation_id')})
        summary = dict(target=200, accepted=len(ids), workers=len(jobs._executor._threads),
                       admission_ms=round(admitted*1000), remaining=len(pending), scope_isolated=isolated,
                       terminal=collections.Counter(r['status'] for r in rows),
                       conversations=unique, correct_wait=passed,
                       post_release_ms=metrics(r['finished_at'] - released for r in rows),
                       queue_ms=metrics(t - released for t in starts.values()),
                       execution_ms=metrics(r['finished_at'] - starts[r['stream_id']] for r in rows
                                            if r['stream_id'] in starts))
        print(json.dumps(summary, ensure_ascii=False))
        (directory / 'metrics.json').write_text(json.dumps(summary), encoding='utf8')
        return 0 if isolated and unique == passed == summary['terminal']['done'] == 200 else 1
    finally:
        gate.set()
        jobs.shutdown(wait=True)
        store.close()


if __name__ == '__main__':
    raise SystemExit(main())

