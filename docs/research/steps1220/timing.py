"""Aggregate database timings only. No request, answer, identifier or location export."""
import json
import math
from pathlib import Path
import sqlite3
from contextlib import closing
from datetime import datetime, timezone


def stats(values):
    items = sorted(v for v in values if isinstance(v, (float, int)) and v >= 0)
    return dict(n=len(items), **{f'p{p}': round(items[math.ceil(len(items)*p/100)-1], 2)
                                 for p in (50, 90, 95) if items})


def audit(db):
    db.execute("BEGIN")
    result = dict(time=datetime.now(timezone.utc).isoformat(), unit='seconds')
    result['status'] = dict(db.execute("SELECT status,count(*) FROM stream_runs GROUP BY status"))
    for label, expr in [('queue', "type='status' AND json_extract(data,'$.status')='running'"),
                        ('first_delta', "type='delta'")]:
        result[label] = stats(x for x, in db.execute(f"""SELECT min(e.ts)-r.created_at
            FROM stream_runs r JOIN stream_events e USING(stream_id)
            WHERE {expr} GROUP BY r.stream_id"""))
    result['done'] = stats(x for x, in db.execute("SELECT finished_at-created_at FROM stream_runs WHERE status='done'"))
    for step in ('intent', 'rag', 'graph', 'llm', 'travel_planning'):
        result[step] = stats(x for x, in db.execute("""SELECT max(json_extract(data,'$.duration_ms'))/1000.0
            FROM stream_events WHERE type='status' AND json_extract(data,'$.step')=?
            AND json_extract(data,'$.duration_ms')>0 GROUP BY stream_id,json_extract(data,'$.id')""", (step,)))
    return result


if __name__ == '__main__':
    path = Path('data-prod/stream_runs.db').resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        report = json.dumps(audit(db), indent=2)
    Path(__file__).with_name('timing.json').write_text(report, encoding='utf8')
    print(report)
