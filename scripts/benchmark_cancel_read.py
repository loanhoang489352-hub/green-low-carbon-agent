"""Synthetic local SQLite cancellation microbenchmark, never production data."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import sqlite3
import sys
import tempfile
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from agent.run_cancellation import SCHEMA, cancellation_requested, cancellation_on_connection


def measure(output):
    samples = {'cold_connection': [], 'reused_connection': []}
    with tempfile.TemporaryDirectory(prefix='cancel-probe-') as folder:
        path = Path(folder) / 'synthetic.db'
        with closing(sqlite3.connect(path)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.executescript(SCHEMA + '''CREATE TABLE agent_runs
                (run_id TEXT PRIMARY KEY,user_id TEXT,conversation_id TEXT);
                INSERT INTO agent_runs VALUES ('probe','synthetic','chat');''')
            writer.commit()
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as reader:
                reader.execute('PRAGMA query_only=ON')

                def cold():
                    return cancellation_requested(path, 'synthetic', 'chat', 'probe')

                def reused():
                    # Same short transaction contract; no long-lived snapshot.
                    reader.execute('BEGIN')
                    try:
                        return cancellation_on_connection(reader, 'synthetic', 'chat', 'probe')
                    finally:
                        reader.rollback()

                calls = {'cold_connection': cold, 'reused_connection': reused}
                for _ in range(20):
                    assert cold() is False and reused() is False
                for index in range(500):
                    order = list(calls) if index % 2 == 0 else list(reversed(calls))
                    for name in order:
                        started = perf_counter_ns()
                        result = calls[name]()
                        elapsed = (perf_counter_ns() - started) / 1e6
                        if result is not False:
                            raise AssertionError('unexpected cancellation')
                        samples[name].append(elapsed)
                writer.execute("INSERT INTO agent_run_cancellations(run_id,user_id,conversation_id) VALUES ('probe','synthetic','chat')")
                writer.commit()
                visible = cold() is True and reused() is True
                if not visible:
                    raise AssertionError('committed cancellation was not visible')
    def stats(values):
        ordered = sorted(values)
        return {'n': len(values), 'p50_ms': ordered[math.ceil(.5 * len(values)) - 1],
                'p95_ms': ordered[math.ceil(.95 * len(values)) - 1], 'max_ms': max(values)}
    result = {'captured_utc': datetime.now(timezone.utc).isoformat(),
              'python': platform.python_version(), 'platform': platform.system(),
              'sqlite': sqlite3.sqlite_version, 'warmup_pairs': 20,
              'percentile': 'nearest-rank', 'cancellation_visible_after_commit': visible,
              'source_sha256': hashlib.sha256((ROOT/'src/agent/run_cancellation.py').read_bytes()).hexdigest(),
              'summary': {name: stats(values) for name, values in samples.items()},
              'samples_ms': samples,
              'limitations': ['Synthetic single-threaded WAL database; no production contention.',
                              'Connection reuse is an experiment, not a production change.',
                              'This is not end-to-end chat latency or a production P95.']}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result['summary'], indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    measure(parser.parse_args().output)
