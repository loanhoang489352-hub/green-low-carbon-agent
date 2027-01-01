"""Paired qualification and equipment-registration diagnostics. Use only local frozen source."""
import pathway as p
from pathway import r,m,W,A
import itertools,tempfile,collections,csv,json
from pathlib import Path
K='ac_temp_up_1c'
def first(ids,key):
    return ids.index(key)+1 if key in ids else 0
def sentences():
    expressions=['关闭待机电源','关掉闲置电器的电源','把电器关机而不让它待机','调高空调温度']
    statements=['我平时就会@。','我偶尔会@。','我打算近期开始@。','我目前没有打算@。','以后都不要推荐@。','这次别推荐@。']
    out=[]
    for lex,intent in itertools.product(range(4),range(len(statements))):
        uid=f'case{lex}u{intent}';profile=p.example(14)
        seq=[('pre',''),('write',statements[intent]),('later','')]
        if intent==4:seq.extend([('restore','恢复推荐@。'),('after','')])
        for step,t in seq:
            msg=t.replace('@',expressions[lex])
            w,a=p.call(uid,profile,**({'text':msg} if t else {}))
            acts=w.plan.actions;ids=r.ids(acts)
            out.append(dict(lex=lex+1,intent=intent+1,step=step,message=msg or '请给我一份家庭节能方案。',
                habits=' '.join(sorted(w.profile.already_doing)),excluded=' '.join(sorted(w.profile.excluded_actions)),
                rank=' '.join(ids),place=first(ids,A),control=first(ids,K),
                query=int(bool(w.belief_clarification)),value=next((x.estimated_saving_kwh for x in acts if x.id==A),'')))
    m.csvwrite('standby_input',out)
def registration():
    out=[]
    for j,cfg in enumerate(r.configs()):
        base=[v for v in cfg['appliances'] if v!='灯具']
        for light,tv,flag in itertools.product([0,1],[0,1],['none','done','veto']):
            dev=base+['灯具']*light+['电视']*tv
            profile={**cfg,'appliances':dev}
            actions=r.plan(profile,'environment',excluded_actions=[A] if flag=='veto' else [],already_doing=[A] if flag=='done' else [])
            ids=r.ids(actions)
            x=next((a for a in actions if a.id==A),None)
            out.append(dict(grid=j+1,city=cfg['city'],n=cfg['family_size'],light=light,tv=tv,size=len(dev),status=flag,
                            rank=' '.join(ids),place=first(ids,A),kwh=x.estimated_saving_kwh if x else '',
                            cny=x.estimated_saving_cny if x else '',kg=x.estimated_saving_co2_kg if x else '',
                            source=int(bool(x.source_ref)) if x else '',basis=x.estimate_note if x else ''))
    m.csvwrite('registration',out)
def effects(tmp):
    with (W/'coexist_rows.csv').open(encoding='utf-8-sig') as f: data=list(csv.DictReader(f))
    assert len(data)==192
    policies=[];checks=[];pairs=[]
    db=m.Store(tmp/'selective.db')
    for action in [K,A]:
        for (x,y,order),cases in itertools.groupby(data,key=lambda v:(v['first'],v['second'],v['withdraw'])):
            uid='pair'+str(len(policies))
            evs=[m.make_event(db,uid,action,kind,'old'+str(i)) for i,kind in enumerate((x,y),1)]
            if order!='none':
                db.retract(user_id=uid,target=action,domain='energy',turn_id='edit',created_at=m.wd(1)+'T05:00:00+00:00',
                    event_id={'first':evs[0].event_id,'second':evs[1].event_id,'all':None}[order])
            live=3 & ~dict(none=0,first=1,second=2,all=3)[order]
            for v in cases:
                day=int(v['day']);guests=int(v['guests']);gold=int(v['truth'])
                active={'long':1,'context':guests,'dated':int(2<=day<=6),'once':0}
                trigger=active[x]+2*active[y]
                bit=int(bool(live & trigger))
                native=m.project(db,uid,action,day,bool(guests))
                assert native==int(v['release']) and bit==gold
                policies.append(dict(action=action,first=x,second=y,withdraw=order,day=day,guest=guests,gold=gold,stored=live,active=trigger,bits=bit,native=native))
        err=sum(v['gold']!=v['native'] for v in policies if v['action']==action)
        for j,cfg in enumerate(r.configs()):
            for goal in r.goals:
                allow=r.ids(r.plan(cfg,goal));block=r.ids(r.plan(cfg,goal,excluded_actions=[action]))
                assert set(block)==set(allow)-{action}
                place=first(allow,action)
                pairs.append(dict(grid=j+1,goal=goal,action=action,allow=' '.join(allow),block=' '.join(block),place=place,errors=err,
                                  present=int(bool(place)),head=int(allow[0]!=block[0]),top3=int(allow[:3]!=block[:3]),set3=int(set(allow[:3])!=set(block[:3]))))
        # Crossing the rows is a deterministic table join. No independent respondent assumption.
    m.csvwrite('reason_bits',policies);m.csvwrite('reason_pair',pairs)
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='registration-',dir=m.ROOT/'.dev-run') as t:
        root=Path(t);p.setup(root)
        try:
            sentences()
            registration()
            effects(root)
        finally:p.close()
