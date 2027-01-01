"""Read only product audit. No utterance, key, location or per-person output."""
import collections, datetime as dt, json, math, re, sqlite3
from pathlib import Path
from contextlib import closing
from statistics import median
start = dt.datetime.fromisoformat('2026-11-19T23:11:00+08:00')
end = start + dt.timedelta(days=30)
root = Path('data-prod')
def active(t, local=False):
    try:
        if isinstance(t,(float,int)): return start.timestamp() <= t < end.timestamp()
        d=dt.datetime.fromisoformat(t)
        if not d.tzinfo: d=d.replace(tzinfo=start.tzinfo if local else dt.timezone.utc)
        return start <= d < end
    except (ValueError,TypeError): return False
def db(name):
    uri=(root/(name+'.db')).resolve().as_uri()+'?mode=ro'
    c=sqlite3.connect(uri,uri=True,timeout=4)
    c.execute('pragma query_only=1')
    return closing(c)
def durations(values):
    seq=sorted(values)
    if not seq:return {}
    return dict(n=len(seq),median_s=round(median(seq),2),p90_s=round(seq[math.ceil(len(seq)*.9)-1],2),over_30s=sum(v>30 for v in seq))
counter=collections.Counter
o={'window':[start.isoformat(),end.isoformat()]}
checks=counter()
for p in root.glob('*.db'):
    try:
        with db(p.stem) as c:
            checks['ok' if c.execute('pragma quick_check').fetchall()==[('ok',)] else 'failed']+=1
    except sqlite3.Error:checks['unreadable']+=1
o['db_check_at_audit']=checks
A,S,R=set(),set(),set()
counts=counter()
with db('short_term') as c:
    for uid,cid,last,raw in c.execute('select m.user_id,m.conversation_id,m.last_activity,c.payload from conversation_meta m join conversations c using(conversation_id)'):
        try:rows=json.loads(raw)
        except ValueError:
            counts['unreadable']+=1
            continue
        recent=[r for r in rows if active(r.get('timestamp') or last,True)]
        if not recent:continue
        A.add((uid,cid))
        counts.update(r['role'] for r in recent if r.get('role') in ('user','assistant'))
        counts['multi_turn']+=sum(r.get('role')=='user' for r in recent)>1
        for i,r in enumerate(recent):
            if r.get('role')!='user':continue
            msg=r.get('content') or ''
            counts['resume_marker']+=bool(re.search('接着|继续|刚才|接上|上次|之前',msg))
            counts['correction_marker']+=bool(re.search('改为|改成|换成|纠正|错了|说错|不是|重新',msg))
            counts['exact_retry_within_three_user_turns']+=any(msg and p.get('role')=='user' and p.get('content')==msg for p in recent[max(0,i-6):i])
o['archive']=dict(conversations=len(A),counts=counts)
statuses,events,steps=counter(),counter(),counter()
elapsed=collections.defaultdict(list)
with db('stream_runs') as c:
    for uid,cid,status,t,f,res in c.execute('select user_id,conversation_id,status,created_at,finished_at,result_json from stream_runs where created_at>=? and created_at<?',(start.timestamp(),end.timestamp())):
        statuses[status]+=1
        if cid:S.add((uid,cid))
        if not res:continue
        obj=json.loads(res)
        intent=obj.get('intent')
        bucket=intent if intent in ('energy_planning','travel_planning') else 'other'
        if f and f>=t:elapsed[bucket].append(f-t)
        for step in obj.get('trace') or []:
            detail=step.get('detail')
            if not isinstance(detail,dict):continue
            k=step.get('step')
            if 'history_budget_tokens' in detail:
                events['history']+=1
                events['history_folded']+=int(detail.get('folded_message_count',0)>0)
            for name,key,metric in [('graph','hits','graph'),('rag','hits','rag'),('profile','pages','wiki'),('memory','count','memory')]:
                if k==name and key in detail and isinstance(detail[key],(float,int)):
                    events[metric+'_steps']+=1
                    events[metric+'_positive']+=int(detail[key]>0)
o['streams']=dict(status=statuses,conversations=len(S),observations=events,by_intent={k:durations(v) for k,v in elapsed.items()})
with db('dialogue_state') as c:
    for uid,cid,status,t in c.execute('select user_id,conversation_id,status,created_at from agent_runs'):
        if active(t):
            steps[status]+=1
            if cid:R.add((uid,cid))
o['agent_runs']=dict(conversations=len(R),status=steps)
o['coverage']=dict(union=len(A|S|R),stream_without_archive=len(S-A),run_without_archive=len(R-A),archive_without_stream=len(A-S))
jev=counter()
daily=collections.defaultdict(counter)
with (root/'logs/app.log').open(encoding='utf8',errors='replace') as log:
    for line in log:
        if 'jev_route provider=' not in line:continue
        m=re.search(r'jev_route provider=openrouter outcome=(\w+)',line)
        if not m:continue
        try: ts=json.loads(line)['ts']
        except (ValueError,KeyError):continue
        if not active(ts,True):continue
        outcome=m[1] if re.fullmatch('accepted|shadow|low_confidence|http_[0-9]{3}|disabled|timeout|unavailable|invalid_transition|invalid_response|network_error',m[1]) else 'other'
        daily[ts[:10]][outcome]+=1
        jev[outcome]+=1
o['jev_router_log']={'outcomes':jev,'daily':daily}
print(json.dumps(o,indent=2))

