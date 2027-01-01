"""Change one valuation assumption at a time in local copies, never product parameters."""
from pathlib import Path
import tempfile,copy
import pathway as p
from pathway import r,m,W,A
def run():
    from agent.energy.policies import APPLIANCE_SAVINGS
    records=[];bases=[]
    for cfg in r.configs():
        acts=r.plan(cfg,'money')
        profile=m.Profile.from_dict(dict(**cfg,priority='money'))
        raw={}
        for a in acts:
            if r.get(a,'co2_kg') is None:continue
            if a.id=='water_bathing_shorter':
                water=cfg['family_size']*9*5*52/1000
                wc=round(water*4,2)
                e=water*1000*4.186*25/3600/.95
            else:
                wc=0
                e,_=m.Planner()._scale_annual_kwh(a.id,APPLIANCE_SAVINGS[a.id],profile)
            assert abs(a.estimated_saving_kwh-e)<.00051
            raw[a.id]=(e,wc)
            if cfg['city']=='beijing':assert a.estimated_saving_cny==round(wc+e*.5969,2)
            bases.append(dict(case=cfg['user_id'],id=a.id,kwh=e,water_cost=wc,original=a.estimated_saving_cny,
                              p1=round(wc+.4883*e,2),p2=round(wc+.5383*e,2),kg=a.estimated_saving_co2_kg))
        for goal in r.goals:
            before=r.rsrt(acts,goal)
            for label in (['p1','p2','standby_unverified'] if cfg['city']=='beijing' else ['standby_unverified']):
                changed=copy.deepcopy(acts)
                for a in changed:
                    if label=='standby_unverified':
                        if a.id==A:
                            a.quantified_fields=[q for q in a.quantified_fields if q not in ('estimated_saving_cny','estimated_saving_co2_kg')]
                            a.estimated_saving_cny=0;a.estimated_saving_co2_kg=0
                    elif a.id in raw:
                        e,wc=raw[a.id]
                        a.estimated_saving_cny=round(wc+e*{'p1':.4883,'p2':.5383}[label],2)
                after=r.rsrt(changed,goal)
                assert after==r.independent(changed,goal)
                records.append(dict(case=cfg['user_id'],goal=goal,setting=label,old=' '.join(before),new=' '.join(after)))
    m.csvwrite('valuation_path',records);m.csvwrite('valuation_basis',bases)
    for label in ['p1','p2','standby_unverified']:
        g=[r.comp(x['old'].split(),x['new'].split()) for x in records if x['setting']==label]
        print(label,len(g),[sum(w) for w in zip(*g)])
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='valuation-',dir=m.ROOT/'.dev-run') as t:
        p.setup(Path(t))
        try:run()
        finally:p.close()
