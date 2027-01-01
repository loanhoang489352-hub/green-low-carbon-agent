"""Event-ID rule evaluated on actual serialized log records. Research implementation only."""
import itertools,sys,tempfile
from pathlib import Path
import mechanisms as m
from mechanisms import setup,make_event,project,csvwrite,cost,wd,save,ROOT
from collections import Counter
def project_ids(events,day,guests,turn_id='new'):
    # Only a specific ID, an explicit replacement, or a target-wide edit listing those IDs retires a record.
    live={}
    for e in sorted(events,key=lambda e:e.seq):
        for key in e.supersedes:live.pop(key,None)
        if e.is_retraction:
            for key in e.value.get('retracted_ids',[]):live.pop(key,None)
        elif e.category=='scoped_constraint':live[e.event_id]=e
    active=set();pending=set()
    for e in live.values():
        typ=e.scope_type
        if e.attribution=='unknown_reason' or typ=='single_turn':
            valid=e.turn_id==turn_id
        elif typ=='date_bounded':
            valid=(not e.valid_from or e.valid_from<=day) and (not e.valid_until or day<=e.valid_until)
        elif typ=='context_conditional':
            if guests is None:
                pending.add(e.target);continue
            valid=e.condition=={'guests_present':guests}
        elif typ=='standing':valid=True
        else:raise ValueError(typ)
        if valid:active.add(e.target)
    return active,pending-active
def main(p):
    setup(p);s=m.Store(p/'test.db');a='ac_temp_up_1c'
    # Use truth table as external test fixture for the four contexts in each trajectory.
    truth={'long':(1,1,1,1),'dated':(1,1,0,0),'once':(0,0,0,0),'context':(0,1,0,1)}
    out={};cache={}
    def get_pool(exclusion):
        if exclusion not in cache:
            h=m.Profile.from_dict(dict(user_id='prop',city='beijing',family_size=3,home_size_sqm=90,
                monthly_electricity_bill=180,uses_gas=False,priority='environment',ac_temp_setting=24,
                appliances=['空调','灯具','冰箱','洗衣机','电热水器'],shower_minutes=8.,shower_flow_lpm=9.,showers_per_person_week=5.,
                water_price_per_m3=4.,excluded_actions=[a] if exclusion else []))
            plan=m.Planner(ranking_mode='utility_v2').generate_plan(h)
            cache[exclusion]=[act.id for act in plan.actions]
            assert cache[exclusion] and ((a not in cache[exclusion])==bool(exclusion))
        return cache[exclusion]
    for n in (2,3):
        cases=itertools.permutations(truth,2) if n==2 else itertools.product(truth,repeat=3)
        rows=[]
        for j,c in enumerate(cases):
            for mask in range(2**n):
                u=f'a{n}-{j}-{mask}'
                events=[make_event(s,u,a,k,'turn'+str(i)) for i,k in enumerate(c)]
                mr=[i for i in range(n) if mask>>i&1]
                if len(mr)==n and n==2:
                    s.retract(user_id=u,target=a,domain='energy',turn_id='all',created_at=wd(1)+'T07:00:00+00:00')
                else:
                    for i in mr:
                        s.retract(user_id=u,target=a,domain='energy',turn_id=f'remove{i}',event_id=events[i].event_id,created_at=wd(1)+f'T0{6+i}:00:00+00:00')
                left=[k for idx,k in enumerate(c) if idx not in mr]
                stream=s.list_events(u,domain='energy')
                for q,(d,v) in enumerate(itertools.product([3,10],[False,True])):
                    expected=int(any(truth[k][q] for k in left))
                    latest=truth[left[-1]][q] if left else 0
                    old=project(s,u,a,d,v)
                    rule=int(a in project_ids(stream,wd(d),v)[0])
                    missing,unsure=project_ids(stream,wd(d),None)
                    pold=get_pool(old);pnew=get_pool(rule);gold=get_pool(expected)
                    rows.append(dict(seq='/'.join(c),withdraw_mask=mask,removed=len(mr),day=d,guests=int(v),truth=expected,
                       last_survivor=latest,release=old,identified=rule,missing_ask=int(bool(unsure)),missing_guess=int(bool(missing)),
                       prior_pool_wrong=int(set(pold)!=set(gold)),ref_pool_wrong=int(set(pnew)!=set(gold)),
                       prior_head_wrong=int(pold[0]!=gold[0]),prior_top3_wrong=int(pold[:3]!=gold[:3])))
        csvwrite(f'targeted{n}',rows)
        def count(rs):
            return dict(**{k:cost(rs,k) for k in ['last_survivor','release','identified']},
                  prior_pool=sum(r['prior_pool_wrong'] for r in rs),ref_pool=sum(r['ref_pool_wrong'] for r in rs),
                  prior_head=sum(r['prior_head_wrong'] for r in rs),prior_top3=sum(r['prior_top3_wrong'] for r in rs),
                  ask=sum(r['missing_ask'] for r in rs),wrong_without_ask=sum(int(r['missing_guess']!=r['truth'] and not r['missing_ask']) for r in rs))
        out[str(n)]={'total':count(rows),**{str(k):count([r for r in rows if r['removed']==k]) for k in range(n+1)}}
        print(n,out[str(n)]['total'],flush=True)
        save('targeted',dict(**out,pools=cache))
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='thesis-id-',dir=ROOT/'.dev-run') as d:main(Path(d))

