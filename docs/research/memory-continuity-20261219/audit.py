"""Read only local product stores. Never print per-user keys, messages, or payloads."""
import json, sqlite3, tempfile, shutil, datetime as dt, collections, pathlib
import importlib.util
import sys
import hashlib
p=pathlib.Path
start=dt.datetime.fromisoformat("2026-12-12T10:46:00+08:00")
end=start+dt.timedelta(days=7)
def snapshot(t):
    src=p('data-prod')/(t+'.db')
    with tempfile.TemporaryDirectory() as temp:
        dst=p(temp)/src.name
        def stat():
            return [(f.stat().st_size,f.stat().st_mtime_ns) if f.exists() else None for f in (src,p(str(src)+'-wal'))]
        b=stat()
        shutil.copyfile(src,dst)
        if b[1]: shutil.copyfile(str(src)+'-wal',str(dst)+'-wal')
        assert stat()==b
        local=sqlite3.connect(dst)
        assert local.execute("pragma quick_check").fetchone()[0]=='ok'
        mem=sqlite3.connect(':memory:')
        local.backup(mem)
        local.close()
        return mem
def timearg(value, zone=dt.timezone.utc):
    date=dt.datetime.fromisoformat(value)
    return (date if date.tzinfo else date.replace(tzinfo=zone)).timestamp()
def active(v, zone=dt.timezone.utc):
    return start.timestamp()<=timearg(v,zone)<end.timestamp()

def compactor(release):
    root=p('.public-run/releases')/release
    key='src/agent/context_compactor.py'
    path=root/key
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    assert json.loads((root/'manifest.json').read_text(encoding='utf8'))['files'][key]['sha256']==sha
    spec=importlib.util.spec_from_file_location('history_'+release.replace('-','_'),path)
    mod=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=mod
    sys.dont_write_bytecode=True
    spec.loader.exec_module(mod)
    return mod

base='20261218-175102-15c58c'
candidate='20261219-033404-e78311'
versions={base:(compactor(base),3,1600),candidate:(compactor(candidate),6,4800)}
replay={rid:collections.Counter() for rid in versions}
def compare(rows):
    for i,row in enumerate(rows):
        if row.get('role')!='user':continue
        past=rows[:i]
        users=[v['content'] for v in past if v.get('role')=='user']
        if not users: continue
        for rid,(mod,keep,budget) in versions.items():
            m=replay[rid]
            prepared=mod.prepare_history(past,keep_turns=keep,budget_tokens=budget,
                query=row['content'] if rid==candidate else '')
            kept=[v['content'] for v in prepared if v['role']=='user']
            metrics=mod.history_metrics(prepared,past,budget_tokens=budget)
            m['followups']+=1
            m['prior_user_turns']+=len(users)
            m['user_roles_kept']+=len(kept)
            m['over_budget']+=metrics['estimated_history_tokens']>budget
            m['total_estimated_tokens']+=metrics['estimated_history_tokens']
            m['two_or_more_prior']+=len(users)>1
            m['two_or_more_reduced_to_at_most_one']+=len(users)>1 and len(kept)<=1
            tail=users[-6:]
            m['all_last_up_to_six_user_texts_verbatim']+=kept[-len(tail):]==tail
            m['all_last_up_to_three_user_texts_verbatim']+=kept[-3:]==users[-3:]
a={'window':[start.isoformat(),end.isoformat()]}
db=snapshot('stream_runs')
streams,users=set(),set()
c=collections.Counter()
statuses=collections.Counter()
turns=collections.defaultdict(list)
for uid,cid,st,raw,ts in db.execute('select user_id,conversation_id,status,result_json,created_at from stream_runs where created_at>=? and created_at<? order by created_at',(start.timestamp(),end.timestamp())):
    statuses[st]+=1
    users.add(uid)
    if cid:streams.add((uid,cid))
    if not raw: continue
    result=json.loads(raw)
    trace=result.get('trace') or []
    c['with_trace']+=bool(trace)
    c['with_result']+=1
    demand={}
    for step in trace:
        k=step['step']
        v=step.get('detail') or {}
        if not isinstance(v,dict):continue
        if k=='intent' and 'act' in v:demand=v
        if 'history_budget_tokens' in v:
            c['history_observed']+=1
            c['non_empty']+=int(v.get('source_message_count',0)>0)
            c['history_folded']+=int(v.get('folded_message_count',0)>0)
            c['folded_to_one_or_less']+=int(v.get('folded_message_count',0)>0 and v['message_count']-v.get('summary_message_count',0)<=2)
        if k=='memory' and 'count' in v:
            c['memory_query']+=1
            c['memory_nonempty']+=int(v['count']>0)
        if k=='profile' and 'pages' in v:
            c['wiki_read']+=1
            c['wiki_nonempty']+=int(v['pages']>0)
        if k in ('graph','rag') and 'hits' in v:
            c[k+'_read']+=1
            c[k+'_nonempty']+=int(v['hits']>0)
            if ts>=end.timestamp()-2*86400:c[k+'_last48_nonempty']+=int(v['hits']>0)
    if cid:turns[(uid,cid)].append((result.get('intent'),demand.get('act'),demand.get('relation')))
a['stream']={'requests':sum(statuses.values()),'statuses':statuses,'distinct_bound_conversations':len(streams),'account_keys':len(users),'observations':c}
paths=collections.Counter()
for rows in turns.values():
    if len(rows)<2:continue
    paths['multi_result_chats']+=1
    for domain in ('travel_planning','energy_planning'):
        if any(r[0]==domain for r in rows[:-1]):paths[domain+'_with_followup']+=1
        if any(i[0]==domain and j[1]=='clarify' for i,j in zip(rows,rows[1:])):paths[domain+'_then_clarify']+=1
    if any(r[2]=='switch' for r in rows):paths['with_switch']+=1
    if any(r[2]=='interrupt' for r in rows):paths['with_interrupt']+=1
a['paths']=paths
db=snapshot('dialogue_state')
runs=[(u,i,s) for u,i,s,t in db.execute('select user_id,conversation_id,status,created_at from agent_runs') if active(t)]
keys={(u,i) for u,i,_ in runs if i}
a['agent_runs']={'total':len(runs),'distinct_bound_conversations':len(keys),'statuses':collections.Counter(s for u,i,s in runs)}
db=snapshot('short_term')
archives=set()
counts=collections.Counter()
for u,i,t,payload in db.execute('select user_id,conversation_id,last_activity,payload from conversations join conversation_meta using(conversation_id)'):
    # short_term.py uses naive datetime.now(), agent_runs uses SQLite CURRENT_TIMESTAMP.
    if not t or not active(t,start.tzinfo):continue
    archives.add((u,i))
    rows=json.loads(payload)
    compare(rows)
    counts['retained_messages']+=len(rows)
    counts['with_multiple_user_turns']+=sum(m['role']=='user' for m in rows)>1
    counts['at_or_above_hot_cache_size']+=len(rows)>=50
    counts['with_presentation']+=any('presentation' in (m.get('metadata') or {}) for m in rows)
a['archive']={'active_conversations':len(archives),'observations':counts,'all_distinct_keys':len(keys|streams|archives),'stream_with_archive':len(archives&streams)}
a['offline_compaction_replay']=replay
db=snapshot('long_term_memory')
a['memories']={'legacy':db.execute('select count(*) from user_memories').fetchone()[0],'structured_active':db.execute("select count(*) from structured_memories where status='active'").fetchone()[0]}
db=snapshot('profile_wiki')
a['wiki']={'pages':db.execute('select count(*) from wiki_pages').fetchone()[0],'synthesis_status':dict(db.execute('select status,count(*) from wiki_synthesis_status group by status'))}
print(json.dumps(a,indent=2))

