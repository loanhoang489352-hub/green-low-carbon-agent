"""Reference projector from the study, with synthetic stand-ins for persisted records.
The caller must select records for just one household and one domain. No prototype imports.
"""
import csv,json
from pathlib import Path
from types import SimpleNamespace
W=Path(__file__).resolve().parent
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

def event(i,typ,interval=None):
    kind={'long':'standing','once':'single_turn','context':'context_conditional','dated':'date_bounded'}[typ]
    lo,hi=interval or (2,6)
    return SimpleNamespace(seq=i,event_id=str(i),target='ac_temp_up_1c',category='scoped_constraint',turn_id=f'prior{i}',
        supersedes=[],is_retraction=False,scope_type=kind,attribution='known',condition={'guests_present':True},
        valid_from=lo,valid_until=hi)
def withdraw(i,ids):
    return SimpleNamespace(seq=i,supersedes=[],is_retraction=True,value={'retracted_ids':[str(z) for z in ids]})
def read(name):
    with (W/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def run():
    count=0
    for k in (2,3):
        for row in read('targeted'+str(k)):
            recs=[event(i,t) for i,t in enumerate(row['seq'].split('/'))]
            mask=int(row['withdraw_mask'])
            if mask:recs.append(withdraw(k,[i for i in range(k) if mask>>i&1]))
            day=int(row['day'])
            a,u=project_ids(recs,day,bool(int(row['guests'])))
            assert not u and bool(a)==bool(int(row['identified']))
            a,u=project_ids(recs,day,None)
            assert bool(u)==bool(int(row['missing_ask'])) and bool(a)==bool(int(row['missing_guess']))
            count+=1
    dates=json.loads((W/'edits_protocol.json').read_text(encoding='utf-8'))
    for row in read('edits_cases'):
        rules=next(x for x in dates['pairs'] if x['name']==row['kind'])
        recs=[event(i,'dated',rules[key]) for i,key in enumerate(row['order'])]
        clear={'none':'','remove_A':'A','remove_B':'B','all':'AB'}[row['mode']]
        if clear:recs.append(withdraw(2,[row['order'].index(k) for k in clear]))
        result=''.join(str(int(bool(project_ids(recs,d,False)[0]))) for d in dates['days'])
        assert result==row['actual']
        count+=3
    assert count==2288
    print('PASS record-specific replay',count,'decisions at known states plus missing-context checks')
if __name__=='__main__':run()

