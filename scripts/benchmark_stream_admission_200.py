"""Synthetic 200-account admission probe; no provider, network or production DB."""
from concurrent.futures import ThreadPoolExecutor
import json
import statistics
from threading import Event, Lock
from time import perf_counter
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from server.chat_jobs import ChatJobStore
from server.errors import APIError


def percentile(values, fraction):
    values = sorted(values)
    return round(values[min(len(values) - 1, int((len(values) - 1) * fraction))], 2)


def main():
    jobs = ChatJobStore(max_running=8, max_queued=192)
    gate, done = Event(), Event()
    lock = Lock()
    counts = {'completed': 0}
    durations = []

    def work(release):
        try:
            gate.wait(15)
        finally:
            release()
            with lock:
                counts['completed'] += 1
                if counts['completed'] == 200:
                    done.set()

    def submit(index):
        started = perf_counter()
        try:
            release = jobs.reserve_stream_turn(f'synthetic-{index}')
            jobs.submit_stream(lambda: work(release))
            with lock:
                durations.append((perf_counter() - started) * 1000)
            return True
        except APIError:
            return False

    try:
        with ThreadPoolExecutor(max_workers=32) as clients:
            results = list(clients.map(submit, range(200)))
        rejected = 0
        try:
            jobs.reserve_stream_turn('synthetic-over-capacity')
        except APIError as error:
            rejected = int(error.status == 429)
        workers = len(jobs._executor._threads)
        admitted = sum(results)
        gate.set()
        settled = done.wait(20)
        report = {'target_accounts': 200, 'admitted': admitted,
                  'over_capacity_429': bool(rejected), 'worker_threads': workers,
                  'admission_p50_ms': percentile(durations, .5),
                  'admission_p95_ms': percentile(durations, .95),
                  'completed': counts['completed'], 'settled': settled,
                  'provider_calls': 0, 'production_traffic': 0}
        print(json.dumps(report, ensure_ascii=False))
        return 0 if admitted == 200 and rejected and workers <= 8 and settled else 1
    finally:
        gate.set()
        jobs.shutdown(wait=True)


if __name__ == '__main__':
    raise SystemExit(main())
