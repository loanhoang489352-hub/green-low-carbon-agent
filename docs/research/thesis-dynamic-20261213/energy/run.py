"""Household handler intervention matrix. Run in repository virtualenv."""
from pathlib import Path
import sys,os,tempfile,json,itertools,hashlib,logging,gc,socket
from collections import Counter
base=Path(__file__).resolve().parent
root=next(p for p in base.parents if (p/'src/agent/energy/handler.py').exists())
sys.path.insert(0,str(root/'src'))
tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
folder=Path(tmp.name).resolve()
os.environ.update(DATA_DIR=str(folder),KNOWLEDGE_BASE_DIR=str(folder/'kb'),ENERGY_LLM_EXPLANATION='false',JEV_ENERGY_RANKING_MODE='off',LLM_MOCK='true',PYTHONDONTWRITEBYTECODE='1')
def denied(*args,**kw): raise AssertionError('offline only')
socket.socket.connect=denied
socket.socket.connect_ex=denied
logging.disable(logging.WARNING)
import paths,db_schema
assert paths.DATA_DIR==folder and all(Path(p).resolve().is_relative_to(folder) for p,_,_ in db_schema.SCHEMAS)
db_schema.init_all_schemas()
from agent.core import GreenAgent
from agent.energy.weekly import WeeklyEnergy
from agent.energy.models import EnergyAction,EnergyPlan,HouseholdProfile
from agent.energy.personalization import remember_confirmed
from agent.energy.household_store import load_profile
from user_profile.user_profile import UserProfileManager

pnames={'money':'节能建议省钱优先','comfort':'节能建议保持舒适优先','easy':'节能建议少折腾优先'}
devices=[['洗衣机','空调'],['洗衣机','空调','电热水器','冰箱']]
a=GreenAgent.__new__(GreenAgent)
manager=UserProfileManager()
a.profile_manager=manager
weekly=WeeklyEnergy()
target='washer_full_load'
bath='water_bathing_shorter'
prompt='请根据已有资料给出家庭节能建议'
def seed(uid,n,d,priority=None):
    hints=dict(city='beijing',family_size=n,appliances=devices[d][:],monthly_electricity_bill=80,
       shower_minutes=8,shower_flow_lpm=9,showers_per_person_week=5,water_price_per_m3=4,uses_gas=False)
    if priority:hints.update(priority=priority)
    p=HouseholdProfile.from_dict(dict(hints,user_id=uid))
    assert remember_confirmed(manager,uid,p,hints,source='chat_explicit')
def ask(uid,msg=prompt,session='next'):
    r=a._handle_energy_planning(uid,msg,uid+'-'+session,None)
    m=r.personalization_info
    assert 'energy_plan' in m and not m['llm_reasoner'].get('llm_used'), list(m)
    z=m['energy_plan']
    assert m['plan_commit']['status']=='saved',m['plan_commit']
    assert [x['action_id'] for x in r.recommendations]==[x['id'] for x in z['actions'][:3]]
    return z
def obj(z):
    return EnergyPlan(**{k:z[k] for k in ['id','user_id','total_estimated_saving_cny','total_estimated_saving_co2_kg','created_at','status']},
        actions=[EnergyAction(**x) for x in z['actions']], profile_snapshot=HouseholdProfile.from_dict(z['profile_snapshot']))
def state(z):
    return dict(priority=z['profile_snapshot']['priority'],all=[r['id'] for r in z['actions']],first3=[r['id'] for r in z['actions'][:3]])
def latest(uid):
    return manager.get_profile(uid,refresh=True)['behavior_profile']['home_energy_usage'].get('priority')
rows=[]
for n,d,(x,y) in itertools.product([1,3,5],[0,1],itertools.permutations(pnames,2)):
    case={'people':n,'devices':d,'initial':x,'new':y,'conditions':{}}
    for u,h in itertools.product([0,1],repeat=2):
        uid=f'test-hh-{len(rows):03d}-{u}{h}'
        seed(uid,n,d)
        first=ask(uid,pnames[x],'initial')
        assert latest(uid)==x and load_profile(uid).priority==x,(latest(uid),x)
        z=weekly.start(uid,obj(first),[target])['week']
        key=z['week_id']
        if u:ask(uid,pnames[y],'update')
        if h:
            w=weekly.feedback(uid,key,target,'none','already')['week']
            assert w['entries'][0]['reference_status']=='linked'
        result=state(ask(uid))
        result['persisted']=latest(uid)
        result['initial3']=state(first)['first3']
        if h:
            w=weekly.feedback(uid,key,target,'none','forgot')['week']
            assert len(w['entries'])==1 and w['verified_savings'] is None
            result['correction']=state(ask(uid,session='correction'))
        case['conditions'][f'{u}{h}']=result
    rows.append(case)
    if len(rows)==1:print(case,flush=True)
def sums(k):
    b=[r['conditions'][k] for r in rows]
    return {'latest_priority':sum(c['priority']==r['new'] for c,r in zip(b,rows)),
       'omits_old_in_all':sum(target not in c['all'] for c in b),
       'omits_old_in_cards':sum(target not in c['first3'] for c in b),
       'joint':sum(c['priority']==r['new'] and target not in c['all'] for c,r in zip(b,rows)),
       'restored':sum(target in c['correction']['all'] for c in b) if k[1]=='1' else None,
       'restored_cards':sum(target in c['correction']['first3'] for c in b) if k[1]=='1' else None}
def diff(k1,k2,rr):
    left,right=zip(*[(r['conditions'][k1],r['conditions'][k2]) for r in rr])
    return [sum(fn(x)!=fn(y) for x,y in zip(left,right)) for fn in [lambda c:set(c['all']),lambda c:c['first3'],lambda c:c['first3'][:1]]]
summary={k:sums(k) for k in ['00','01','10','11']}
deltas={k1+'-'+k2:diff(k1,k2,rows) for k1,k2 in [('00','10'),('01','11'),('00','01'),('10','11'),('00','11')]}
per_pair={x+'-'+y:diff('01','11',[r for r in rows if r['initial']==x and r['new']==y]) for x,y in itertools.permutations(pnames,2)}
audit=[]
for n,d,t in itertools.product([1,3,5],[0,1],[None,*pnames,'environment']):
    uid=f'test-extra-{len(audit)}'
    seed(uid,n,d,t)
    z=ask(uid)
    vals={s['id']:{'kind':s['estimate_kind'],'title':s['title'],'fields':s['quantified_fields'],
         'water':s['estimated_saving_water_m3'],'kwh':s['estimated_saving_kwh'],'co2':s['estimated_saving_co2_kg'],'yuan':s['estimated_saving_cny'],
         'inputs':s['estimate_details'] if s['id']==bath else None} for s in z['actions']}
    audit.append(dict(people=n,devices=d,setting=t,choices=state(z),values=vals))
    if n==3 and d==1 and t=='money':
        w=weekly.start(uid,obj(z),[bath])['week']
        example=[]
        for level in ['none','partial','full']:
            w=weekly.feedback(uid,w['week_id'],bath,level)['week']
            example.append({e:w[e] for e in ['active_days','record_count','measurement_status','verified_savings']}|{'level':level})
        print(vals[bath],flush=True)
print(summary,deltas,per_pair,example)
hashes={}
for mod in tuple(sys.modules.values()):
    path=getattr(mod,'__file__',None)
    if path and Path(path).resolve().is_relative_to(root/'src') and path.endswith('.py'):
        p=Path(path).resolve()
        hashes[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
for p in [root/'config/carbon_factors.json',Path(__file__).resolve()]:
    hashes[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
for name,v in [('sources',hashes),('results',dict(summary=summary,deltas=deltas,per_pair=per_pair,levels=example,cases=rows,extra=audit))]:
    (base/(name+'.json')).write_text(json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True),encoding='utf8')
gc.collect()
tmp.cleanup()
