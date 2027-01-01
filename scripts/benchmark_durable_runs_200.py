"""200 isolated durable runs through SQLite and fixed workers, with a fake agent."""
import json
import os
from pathlib import Path
import sys
import time
from threading import Event
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / '.dev-run' / 'high-concurrency-20261209' / 'durable-load'
DATA.mkdir(parents=True, exist_ok=True)
os.environ['DATA_DIR'] = str(DATA)
sys.path.insert(0, str(ROOT / 'src'))

import server.chat_jobs as chat_jobs
from server.chat_jobs import ChatJobStore
from server.stream_runs import StreamRunStore, spawn_run


def main():
    db_path = DATA / ('runs-' + str(int(time.time() * 1000)) + '.db')
    store = StreamRunStore(db_path)
    jobs = ChatJobStore(max_running=8, max_queued=192)
    chat_jobs._store = jobs
    gate = Event()

    class FakeAgent:
        def chat_enhanced(self, user_id, message, conversation_id, **kwargs):
            if not gate.wait(20):
                raise TimeoutError('synthetic gate timeout')
            return SimpleNamespace(message='ok', conversation_id=conversation_id or 'synthetic')

    agent = FakeAgent()
    run_ids = []
    started = time.perf_counter()
    try:
        for index in range(200):
            user = f'load-user-{index}'
            request = {'message': 'synthetic'}
            run_id, created = store.start_run(user, f'load-request-{index}', request)
            assert created
            spawn_run(run_id, user, request, agent, store=store)
            run_ids.append(run_id)
        admission_ms = round((time.perf_counter() - started) * 1000, 1)
        threads = len(jobs._executor._threads)
        queued = sum(store.get_run(run_id)['status'] == 'queued' for run_id in run_ids)
        gate.set()
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            statuses = [store.get_run(run_id)['status'] for run_id in run_ids]
            if all(status in ('done', 'failed', 'cancelled') for status in statuses):
                break
            time.sleep(.05)
        statuses = [store.get_run(run_id)['status'] for run_id in run_ids]
        report = {'target': 200, 'admitted': len(run_ids), 'queued_before_release': queued,
                  'worker_threads': threads, 'admission_total_ms': admission_ms,
                  'done': statuses.count('done'), 'failed': statuses.count('failed'),
                  'cancelled': statuses.count('cancelled'),
                  'end_to_end_total_ms': round((time.perf_counter() - started) * 1000, 1),
                  'provider_calls': 0, 'production_traffic': 0}
        print(json.dumps(report, ensure_ascii=False))
        return 0 if len(run_ids) == 200 and threads <= 8 and statuses.count('done') == 200 else 1
    finally:
        gate.set()
        jobs.shutdown(wait=True)


if __name__ == '__main__':
    raise SystemExit(main())
