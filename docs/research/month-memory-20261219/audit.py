"""Run from repo root. Only release metadata and aggregate counts leave process memory."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3


END = datetime.fromisoformat('2026-12-19T23:11:00+08:00')
START = END - timedelta(days=30)


def snapshot(name):
    path = Path('data-prod', name+'.db').resolve(strict=True)
    dest = sqlite3.connect(':memory:')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as src:
        src.backup(dest)
    assert dest.execute('PRAGMA quick_check').fetchall()==[('ok',)]
    return dest


def inside(ts):
    try:
        t = datetime.fromisoformat(ts)
        if not t.tzinfo:
            t = t.replace(tzinfo=END.tzinfo)
        return START <= t < END
    except (TypeError, ValueError):
        return False


def summarize():
    aggregate = Counter()
    with closing(snapshot('short_term')) as c:
        for raw, last in c.execute('''SELECT payload,last_activity FROM conversations
                JOIN conversation_meta USING (conversation_id)'''):
            try:
                rows = json.loads(raw)
            except ValueError:
                aggregate['invalid_payload'] += 1
                continue
            users = [str(r.get('content','')) for r in rows
                     if r.get('role')=='user' and inside(r.get('timestamp') or last)]
            if not users:
                continue
            aggregate['with_user_turns'] += 1
            aggregate['user_turns'] += len(users)
            aggregate['questions_or_hypotheticals'] += sum(
                bool(re.search(r'[?？]|[吗呢][。！!]?$|是否|假设|如果|多少|怎么|如何|什么', s)) for s in users)
            aggregate['task_time_markers'] += sum(
                bool(re.search(r'这次|本次|这趟|今天|明天|临时|暂时', s)) for s in users)
            aggregate['correction_markers'] += sum(
                bool(re.search(r'改成|改为|改一下|换成|换一个|重新|说错了', s)) for s in users)
            aggregate['explicit_save_markers'] += sum(
                bool(re.search(r'记住|记下来|记一下|别忘了', s)) for s in users)
            aggregate['repeated_subject_chats'] += any(sum(k in s for s in users) >= 2
                for k in ('预算','空调','电费','地铁','公交','路线','节能','出行','酒店','步行'))
    with closing(snapshot('cognitive_memory')) as c:
        memory = {table:c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
                  for table in ('memory_turns','memory_sources','rollout_summaries','user_memory_summary')}
        memory['episodes_by_status'] = dict(c.execute('SELECT status, COUNT(*) FROM episodic_memories GROUP BY status'))
    with closing(snapshot('long_term_memory')) as c:
        memory['structured_by_status'] = dict(c.execute('SELECT status,COUNT(*) FROM structured_memories GROUP BY status'))
    return dict(window=[START.isoformat(),END.isoformat()],archive=aggregate,store_at_audit=memory)


if __name__=='__main__':
    print(json.dumps(summarize(), indent=2))
