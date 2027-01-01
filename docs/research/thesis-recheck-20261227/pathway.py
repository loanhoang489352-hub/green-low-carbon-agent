"""Isolated, synthetic exercises of a pinned household planning handler. No model calls."""
from pathlib import Path
import json,csv,itertools,logging,tempfile,os,sys,collections,statistics,hashlib,copy
from types import SimpleNamespace
import mechanisms as m
import ranking as r
W=m.W
A='unplug_standby'
ST=['无意向','意向','准备','行动','维持']
LABELS={'money':'省钱','environment':'减碳','comfort':'舒适','easy':'少折腾'}
def setup(tmp):
    global svc,opt,Handler,invoke,merge,theory,state_fn,close,record
    pin=json.loads((W/'pinned.json').read_text(encoding='utf8'))
    assert m.R.name==pin['release'] and all(m.sha(m.R/f)==h for f,h in pin['files'].items())
    os.environ.update(ENERGY_LLM_EXPLANATION='off',GREEN_AGENT_BEHAVIOR_CLOSURE='enabled',
        JEV_ENERGY_RANKING_MODE='off',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    m.W=tmp
    m.setup(tmp)
    assert json.loads((tmp/'pinned.json').read_text(encoding='utf8'))['files']==pin['files']
    m.W=W
    import paths
    assert paths.HOUSEHOLDS_DB.parent.resolve()==tmp.resolve() and paths.REPORTS_DIR.parent.resolve()==tmp.resolve()
    from db_schema import init_all_schemas
    from db.connection import close_all as close
    init_all_schemas()
    from agent.energy.handler import EnergyServices as svc, EnergyHandler as Handler,EnergyOptions as opt
    from agent.domain_execution import DomainInvocation as invoke
    from agent.core import GreenAgent
    from agent.energy.task_state import priority_overlay as state_fn,record_priority as record
    from user_profile import theory_profile as theory
    assert theory.policy()=='explicit_and_review'
    merge=lambda p,h:GreenAgent._merge_household_hints(None,p,h)
def state(uid,cid,goal,word):
    result={'active_domain':'energy','task_envelopes':{'energy':dict(task_id='check01',version=1,status='active',user_id=uid,conversation_id=cid)}}
    record(result,LABELS[goal]+'优先' if word==0 else '我更在意'+LABELS[goal])
    return result
def example(index,goal='environment',**items):
    cfg=list(r.configs())[index].copy()
    cfg.pop('user_id')
    cfg.update(priority=goal,**items)
    return dict(behavior_profile=dict(home_energy_usage=cfg))
def marked(main,label,subject='节电'):
    e=theory.mine(f'我{subject}处于{label}阶段。')
    assert any(x['kind']=='stage' and x['value']==label and not x['derived'] for x in e)
    return theory.merge(main,e)[0]
def call(uid,main,text='请给我一份家庭节能方案。',*,cid='conversation1',plan='draft',state_input=None,level=1):
    prof=SimpleNamespace(get_profile=lambda *a,**k:copy.deepcopy(main))
    task=SimpleNamespace(load=lambda *a,**k: copy.deepcopy(state_input or {}))
    service=svc(prof,task,merge,lambda *a,**k:dict(delegation_level=level),None,None,
                SimpleNamespace,logging.getLogger('isolated'))
    handler=Handler(service,opt(plan_stage=plan,llm_truly_available=False))
    w=handler.prepare(invoke(uid,cid,text))
    assert w.belief_projection is not None and not w.hints,(text,w.hints)
    w=handler.propose(w)
    w=handler.execute(w)
    v=handler.validate(w)
    assert v.status=='complete' and not v.problems and w.plan.actions
    ans=handler.finalize(w,v)
    assert not w.llm_reasoner_meta.get('llm_used') and not w.llm_reasoner_meta.get('llm_real')
    assert w.saved and ans.personalization_info['plan_stage']==plan
    assert [x['action_id'] for x in ans.recommendations]==r.ids(w.plan.actions)[:3]
    assert w.behavior_scaffold and w.behavior_scaffold['enabled']
    return w,ans

def sig(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def roots(act):
    """Separate ContextBuilder knowledge input probe. No retrieval in handler on this path."""
    from agent.context_builder import ContextBuilder,ContextOptions
    seen=[]
    def log_root(aid,entity_type):
        assert entity_type=='action'
        seen.append(aid)
        return None
    builder=ContextBuilder(kg_store=SimpleNamespace(find_entity_by_name=log_root))
    ctx=builder.build('probe',action_ids=act,options=ContextOptions(include_profile=False,include_knowledge=True,include_schema=False,compact_household=True,profile_hop=1,knowledge_hop=1,max_chars=4000))
    return seen
def stage():
    out=[]; probes=[]
    for j,ban,st in itertools.product(range(96),[0,1],ST):
        uid='stage'+str(len(out)+1)
        profile=marked(example(j,excluded_actions=([A] if ban else [])),st)
        work,ans=call(uid,profile)
        a,b=call(uid,profile,plan='post_action')
        s=work.behavior_scaffold;t=a.behavior_scaffold
        ids=r.ids(work.plan.actions);ids2=r.ids(a.plan.actions)
        ks=roots(ids)
        assert ks==ids and ((A in ids)==(ban==0))
        actions=[q.to_dict() for q in work.plan.actions]
        scores=work.plan.scoring_summary
        assert all(q['source_ref'] for q in actions)
        parts=ans.message.splitlines()
        assert len(parts)>3 and parts[0].startswith('**家庭') and '按' in parts[1]
        tail=parts[2]
        note=t['top_slot_suggestion']
        out.append(dict(grid=j+1,exclude=ban,input=st,heater=int('电热水器' in work.profile.appliances),
            stage=s['stage'],kind=s['scaffold_type'],cue=tail,head=ids[0],rank=' '.join(ids),
            actions=sig(actions),source=sig([x['source_ref'] for x in actions]),scores=sig(scores),root=' '.join(ks),
            body=sig(parts[:2]+parts[3:]),post_stage=t['stage'],post_kind=t['scaffold_type'],post_top=note,
            post_show=int(note in b.message),post_rank=' '.join(ids2),post_actions=sig([q.to_dict() for q in a.plan.actions]),
            when_if=int(bool(t['if_then_plan'])),post_exposed=int('behavior_scaffold' in b.personalization_info),
            draft_exposed=int('behavior_scaffold' in ans.personalization_info),
            post_title=int(a.plan.actions[0].title in note)))
        if (len(out)%200)==0:print(len(out),flush=True)
    m.csvwrite('stage_path',out)
    basic=example(14)
    old=dict(basic,eco_profile={'behavior_stage':'维持'})
    cases=[('missing',basic),('global',old),('pending',theory.merge(basic,theory.mine('我节电正在准备。'))[0]),
           ('two_self_reports',marked(marked(basic,'无意向'),'维持'))]
    for st in ST:
        cases.extend([('water_only_'+st,marked(basic,st,'节水')),('commute_only_'+st,marked(basic,st,'通勤骑车')),
            ('overrides_global_'+st,marked(old,st))])
        cases.extend((f'dual_{st}_{ws}',marked(marked(basic,st),ws,'节水')) for ws in ST)
    for label,prof in cases:
        w,a=call('testcase'+str(len(probes)+1),prof,plan='post_action')
        v=theory.projection(prof,behavior_key='home_reduce_electricity')
        d=v['targets'][0];s=w.behavior_scaffold
        probes.append(dict(case=label,pending=d['pending_count'],status='/'.join(z['status'] for z in d['facets']['stage']),
                           output=s['stage'],kind=s['scaffold_type'],head=r.ids(w.plan.actions)[0],shown=int(s['top_slot_suggestion'] in a.message)))
    m.csvwrite('stage_controls',probes)
    return out,probes
def task_check():
    out=[]
    for i,((base,tsk,current),q,h) in enumerate(itertools.product(itertools.permutations(LABELS,3),[0,1],[0,1])):
        uid='conflict'+str(i+1);cid='session1';cfg=example(14,base)
        st=state(uid,cid,tsk,q)
        for step,session,txt,goal in [('initial','new','',base),('task',cid,'',tsk),('turn',cid,('仅本轮' if h==0 else '本轮')+LABELS[current]+'优先',current),('next',cid,'',tsk),('revisit','session2','',base)]:
            w,a=call(uid,cfg,**({'text':txt} if txt else {}),state_input=st,cid=session)
            ss=w.plan.scoring_summary
            order=r.ids(w.plan.actions)
            f=copy.deepcopy(cfg['behavior_profile']['home_energy_usage'])
            f['user_id']='standalone';f.pop('priority')
            check=m.Planner(ranking_mode='utility_v2').generate_plan(m.Profile.from_dict(dict(**f,priority=goal)))
            std=r.ids(check.actions)
            out.append(dict(sequence=i+1,q=q,h=h,base=base,task=tsk,turn=current,step=step,expected=goal,
                written=st['task_envelopes']['energy'].get('priority_constraint',{}).get('value',''),
                read=state_fn(st,user_id=uid,conversation_id=session).get('priority',''),effective=w.profile.priority,projected=w.belief_projection.effective_priority,
                message_title=a.message.splitlines()[0],turn_field=w.turn_priority or '',scored=ss['priority'],
                weights=json.dumps(ss['weights'],sort_keys=True),reference=json.dumps(check.scoring_summary['weights'],sort_keys=True),rank=' '.join(order),benchmark=' '.join(std)))
    m.csvwrite('priority_path',out)
    return out
def run():
    task_check()
    if '--priority-only' in sys.argv:return
    stage()
    files={str(p.relative_to(m.R).as_posix()):m.sha(p) for v in list(sys.modules.values())
           if getattr(v,'__file__',None) and (p:=Path(v.__file__).resolve()).is_relative_to(m.R) and p.suffix=='.py'}
    for k in ['config/theory_profile.json','config/carbon_factors.json','knowledge_base/basic/daily_living.md']:
        files[k]=m.sha(m.R/k)
    m.save('pathway_pins',dict(release=m.R.name,python=sys.version.split()[0],files=dict(sorted(files.items()))))

def main():
    with tempfile.TemporaryDirectory(prefix='research-',dir=m.ROOT/'.dev-run') as t:
        tmp=Path(t)
        setup(tmp)
        try:run()
        finally:close()
if __name__=='__main__':main()
