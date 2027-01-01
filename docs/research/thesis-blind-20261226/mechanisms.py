"""No live services. Fixed-release, forward-only event replay in an isolated temporary directory."""
from pathlib import Path
import os,sys,tempfile,hashlib,logging,json,csv,itertools,collections,math,platform,socket
from datetime import date,timedelta
W=Path(__file__).resolve().parent;ROOT=W.parents[2]
REL='20261226-111448-40054b'
R=Path(os.environ.get('BLIND_EVAL_RELEASE',str(ROOT/'.public-run/releases'/REL))).resolve()
assert (R/'src/user_profile/belief_ledger.py').is_file()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,data):
    (W/(name+'.json')).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
def csvwrite(name,rows):
    with (W/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        o=csv.DictWriter(f,fieldnames=list(rows[0].keys()));o.writeheader();o.writerows(rows)
def disable(*args,**kwargs): raise AssertionError('External I/O disabled')
def setup(tmp):
    global Store,Profile,Planner,score,scr,paths
    os.environ.update(DATA_DIR=str(tmp),KNOWLEDGE_BASE_DIR=str(tmp/'kb'),LLM_MOCK='true',
        GREEN_AGENT_RSI_ONLINE_PREF='off',GREEN_AGENT_TARIFF_PROFILE='default',
        GREEN_AGENT_RANKING_MODE='utility_v2')
    os.environ.pop('GREEN_AGENT_COMFORT_SOFT_PREF',None)
    sys.path.insert(0,str(R/'src'));sys.path.insert(1,str(R))
    socket.create_connection=disable;socket.socket.connect=disable;socket.getaddrinfo=disable
    logging.disable(logging.CRITICAL)
    import paths
    from user_profile.belief_ledger import ScopedBeliefStore as Store
    from agent.energy.models import HouseholdProfile as Profile
    from agent.energy.planner import EnergyPlanner as Planner
    import agent.decision.scorer as scr
    score=scr.score_energy_actions
    assert paths.DATA_DIR.resolve()==tmp.resolve() and paths.PROJECT_ROOT.resolve()==R
    files=['src/user_profile/belief_ledger.py','src/user_profile/belief_extractor.py','src/agent/decision/scorer.py','src/agent/energy/planner.py','src/agent/energy/constraint_application.py','src/agent/energy/handler.py','src/agent/energy/estimation.py','src/agent/energy/jev_ranker.py','src/agent/energy/policies.py','src/agent/energy/models.py','config/carbon_factors.json']
    save('pinned',dict(release=R.name,python=platform.python_version(),files={k:sha(R/k) for k in files},environment='sqlite temp, LLM_MOCK, online preference off, no network'))
base=date(2026,1,1)
def wd(n):return (base+timedelta(days=n)).isoformat()
def make_event(store,uid,tgt,kind,n,source_day=0,**kw):
    args={'scope_type':'standing','attribution':'temporary_barrier'}
    if kind=='context':args.update(scope_type='context_conditional',condition={'guests_present':True})
    elif kind=='dated':args.update(scope_type='date_bounded',valid_from=wd(2),valid_until=wd(6))
    elif kind=='once':args.update(scope_type='single_turn')
    elif kind=='unknown':args.update(attribution='unknown_reason')
    elif kind=='long':args.update(attribution='standing_dislike')
    else:raise ValueError(kind)
    args.update(kw)
    return store.record_event(user_id=uid,domain='energy',category='scoped_constraint',target=tgt,
        value={'excluded':True},turn_id=n,created_at=wd(source_day)+'T10:00:00+00:00',**args)
def project(store,u,a,d,v,method='scoped_belief',turn='new',ttl=7):
    return int(a in store.project(u,domain='energy',eval_date=wd(d),turn_id=turn,
        eval_context={} if v is None else {'guests_present':v},strategy=method,uniform_ttl_days=ttl).excluded_targets)
def cost(rows,arm):
    fn=sum(int(r['truth'] and not r[arm]) for r in rows)
    fp=sum(int(not r['truth'] and r[arm]) for r in rows)
    return dict(n=len(rows),blocked=sum(r['truth'] for r in rows),wrong_restore=fn,wrong_block=fp,errors=fn+fp)
def scope(tmp):
    s=Store(tmp/'scope.db'); a='ac_temp_up_1c'; days=[0,1,2,6,7,8,14,21]
    # Context pairs at equal ages test the information lower bound. Date truth is enumerated, not read from software.
    ttl_list=list(range(22))
    kinds=['context_on','context_off','dated','long','once','unknown']
    rows=[]
    for kind in kinds:
        make_event(s,kind,a,kind.split('_')[0],'old')
        for d in days:
            v=kind=='context_on'
            truth=int(kind in ['context_on','long'] or (kind=='dated' and d in [2,6]))
            r=dict(case=kind,day=d,truth=truth,never=0,forever=1,
                ttl7_simple=int(d<=7),ttl7_implementation=project(s,kind,a,d,v,'recency_ttl'),
                simple_typed=int(kind=='long' or (kind=='dated' and 2<=d<=6) or (kind.startswith('context') and v)),
                scope=project(s,kind,a,d,v),missing_ctx=project(s,kind,a,d,None),
                flipped_ctx=project(s,kind,a,d,not v))
            rows.append(r)
    ttl_curve=[]
    for t in ttl_list:
        for q in rows:
            q['age']=int(q['day']<=t)
            q['mixed']=project(s,q['case'],a,q['day'],q['case']=='context_on','recency_ttl',ttl=t)
        ttl_curve.append(dict(days=t,age=cost(rows,'age'),implemented=cost(rows,'mixed')))
    for q in rows:del q['age'],q['mixed']
    csvwrite('scope_rows',rows)
    out={'days':days,'arms':{k:cost(rows,k) for k in list(rows[0].keys())[3:]},'thresholds':ttl_curve}
    # Directly distinguish a request flag from receipt of a reply.
    out['same_turn']={}
    for key in ('once','unknown'):
        proj=s.project(key,domain='energy',eval_date=wd(0),turn_id='old')
        out['same_turn'][key]=[a in proj.excluded_targets,len(proj.pending_clarifications)]
    # Identical target, initially two reasons. Retracting one ID must leave the other operative.
    multi=[]
    for j,(x,y) in enumerate(itertools.permutations(['dated','long','context','once'],2)):
        for rem in ['none','first','second','all']:
            uid=f'pair{j}-{rem}'
            ex=make_event(s,uid,a,x,'old1');ey=make_event(s,uid,a,y,'old2')
            if rem!='none':
                s.retract(user_id=uid,target=a,domain='energy',turn_id='edit',created_at=wd(1)+'T05:00:00+00:00',
                    event_id={'first':ex.event_id,'second':ey.event_id,'all':None}[rem])
            for d,v in itertools.product([3,10],[False,True]):
                # Independent business labels for day 3 and day 10.
                active={'long':True,'context':v,'once':False,'dated':d==3}
                truth=int(any(active[z] for z,deleted in [(x,rem in ('first','all')),(y,rem in ('second','all'))] if not deleted))
                def matches(t):
                    return t=='long' or t=='context' and v or t=='dated' and 2<=d<=6
                latest=int(rem not in ['second','all'] and matches(y))
                available=[(key,k) for key,k in [('first',x),('second',y)] if key!=rem and rem!='all']
                multi.append(dict(first=x,second=y,withdraw=rem,day=d,guests=int(v),truth=truth,last_write=latest,
                    latest_surviving=int(bool(available) and matches(available[-1][1])),
                    release=project(s,uid,a,d,v),event_set=int(any(matches(t) for _,t in available))))
    csvwrite('coexist_rows',multi)
    out['coexist']={g:{k:cost([r for r in multi if g=='total' or r['withdraw']==g],k) for k in ('last_write','latest_surviving','release','event_set')} for g in ['total','none','first','second','all']}
    # Orthogonal checks on weights (context > date > standing, single-turn over all) with identical source.
    weights=[]
    for i,perm in enumerate(itertools.permutations(['standing','context_conditional','single_turn','date_bounded'])):
        u=f'pref{i}'
        for scope_type in perm:
            priority={'standing':'money','single_turn':'comfort','context_conditional':'easy','date_bounded':'environment'}[scope_type]
            s.record_event(user_id=u,domain='energy',category='soft_preference',target='priority_weights',value={'priority':priority},
                attribution='explicit_preference',scope_type=scope_type,turn_id='current' if scope_type=='single_turn' else 'past',
                valid_from=wd(0) if scope_type=='date_bounded' else None,valid_until=wd(6) if scope_type=='date_bounded' else None,
                condition={'guests_present':True} if scope_type=='context_conditional' else {},created_at=wd(0)+'T05:00:00+00:00')
        for turn,d,v,expected in [('current',2,True,'comfort'),('other',3,True,'easy'),('other',3,False,'environment'),('other',8,False,'money')]:
            got=s.project(u,domain='energy',eval_date=wd(d),eval_context={'guests_present':v},turn_id=turn)
            weights.append(dict(order='/'.join(perm),turn=turn,day=d,context=v,expected=expected,actual=got.effective_priority))
    csvwrite('priorities',weights);out['priorities']=[sum(r['actual']==r['expected'] for r in weights),len(weights)]
    save('scope',out)
    print('scope',out['arms'],out['coexist']['total'],out['priorities'])
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='thesis-',dir=ROOT/'.dev-run') as t:
        setup(Path(t));scope(Path(t))

